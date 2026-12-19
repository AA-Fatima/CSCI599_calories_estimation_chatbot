"""
Generate embeddings for all dishes and USDA foods in PostgreSQL.

Run this script ONCE after: 
1.Setting up the database
2.Migrating your dishes data to PostgreSQL

Usage:
    python scripts/generate_embeddings.py
"""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path so we can import app modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from loguru import logger

from app.config import settings
from app.models.database import Dish, USDAFood
from app.services.embedding import embedding_service


async def generate_dish_embeddings():
    """Generate embeddings for all dishes."""
    
    # Create database connection
    engine = create_async_engine(settings.database_url, echo=False)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get all dishes
        result = await db.execute(select(Dish))
        dishes = list(result.scalars().all())
        
        logger.info(f"Found {len(dishes)} dishes to process")
        
        if not dishes:
            logger.warning("No dishes found in database!")
            return
        
        # Process in batches
        batch_size = settings.migration_batch_size  # 100 from your config
        total_processed = 0
        
        for i in range(0, len(dishes), batch_size):
            batch = dishes[i:i + batch_size]
            
            # ===========================================
            # THIS IS THE KEY PART - Combine names!  
            # ===========================================
            texts = []
            for dish in batch:
                # Combine English + Arabic names for better matching
                text = dish.dish_name
                if dish.dish_name_arabic:
                    text = f"{dish.dish_name} {dish.dish_name_arabic}"
                texts.append(text)
            
            # Generate embeddings in batch (faster!)
            logger.info(f"Generating embeddings for batch {i//batch_size + 1}...")
            embeddings = embedding_service.encode_batch(texts)
            
            # Update each dish with its embedding
            for dish, embedding in zip(batch, embeddings):
                dish.embedding = embedding
            
            # Commit batch
            await db.commit()
            total_processed += len(batch)
            logger.info(f"   Processed {total_processed}/{len(dishes)} dishes")
        
        logger.success(f"✅ Generated embeddings for {total_processed} dishes")
    
    await engine.dispose()


async def generate_usda_embeddings():
    """Generate embeddings for all USDA foods."""
    
    engine = create_async_engine(settings.database_url, echo=False)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as db:
        # Get all USDA foods without embeddings
        result = await db.execute(
            select(USDAFood).where(USDAFood.embedding == None)
        )
        foods = list(result.scalars().all())
        
        logger.info(f"Found {len(foods)} USDA foods to process")
        
        if not foods:
            logger.info("All USDA foods already have embeddings!")
            return
        
        # Process in batches
        batch_size = settings.migration_batch_size
        total_processed = 0
        
        for i in range(0, len(foods), batch_size):
            batch = foods[i:i + batch_size]
            
            # Get descriptions
            texts = [food.description for food in batch]
            
            # Generate embeddings
            logger.info(f"Generating USDA embeddings batch {i//batch_size + 1}...")
            embeddings = embedding_service.encode_batch(texts)
            
            # Update each food
            for food, embedding in zip(batch, embeddings):
                food.embedding = embedding
            
            await db.commit()
            total_processed += len(batch)
            logger.info(f"   Processed {total_processed}/{len(foods)} USDA foods")
        
        logger.success(f"✅ Generated embeddings for {total_processed} USDA foods")
    
    await engine.dispose()


async def main():
    """Run embedding generation for all tables."""
    
    logger.info("="*60)
    logger.info("EMBEDDING GENERATION SCRIPT")
    logger.info("="*60)
    logger.info(f"Using model: {settings.embedding_model}")
    logger.info(f"Embedding dimension: {settings.embedding_dimension}")
    logger.info("")
    
    # Generate dish embeddings
    logger.info("📍 Step 1: Generating dish embeddings...")
    await generate_dish_embeddings()
    
    logger.info("")
    
    # Generate USDA embeddings
    logger.info("📍 Step 2: Generating USDA food embeddings...")
    await generate_usda_embeddings()
    
    logger.info("")
    logger.success("🎉 All embeddings generated successfully!")


if __name__ == "__main__": 
    asyncio.run(main())