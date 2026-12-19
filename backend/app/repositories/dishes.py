"""
Simplified dishes repository using pure semantic search.
No complex text matching - let embeddings do their job.
"""

from __future__ import annotations

from typing import Optional, Tuple, List, Dict
from dataclasses import dataclass

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.models.database import Dish
from app.config import settings


@dataclass
class SearchResult:
    """Result of a dish search."""
    dish: Dish
    similarity: float
    from_user_country: bool


class DishesRepository:
    """Repository for dishes with semantic search and country priority."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def search_with_country_priority(
        self,
        query_embedding: List[float],
        user_country: str,
        threshold: Optional[float] = None,
        enable_backoff: bool = True,
    ) -> Optional[SearchResult]:
        """
        Semantic search with country priority.
        
        Args:
            query_embedding: Query vector embedding
            user_country: User's country for prioritization
            threshold: Similarity threshold (default from settings)
            enable_backoff: Whether to try lower thresholds if no match found
            
        Returns:
            SearchResult with dish, similarity score, and country match flag
        """
        base_threshold = threshold if threshold is not None else settings.similarity_threshold
        
        logger.info(f"Searching dishes for country: {user_country}, threshold: {base_threshold}")
        
        # Define threshold schedule for backoff
        thresholds = [base_threshold]
        if enable_backoff:
            # Try progressively lower thresholds: 0.65 -> 0.60 -> 0.55 -> 0.50
            current = base_threshold
            while current > 0.50 and len(thresholds) < 4:
                current = round(current - 0.05, 2)
                thresholds.append(current)
        
        # 1. Search in user's country first
        for th in thresholds:
            result = await self._vector_search(
                query_embedding=query_embedding,
                country=user_country,
                threshold=th,
            )
            if result:
                dish, similarity = result
                logger.info(
                    f"Found in user country '{user_country}': {dish.dish_name} "
                    f"(similarity: {similarity:.3f}, threshold: {th:.2f})"
                )
                return SearchResult(
                    dish=dish,
                    similarity=similarity,
                    from_user_country=True,
                )
        
        # 2. Search in other countries
        for th in thresholds:
            result = await self._vector_search(
                query_embedding=query_embedding,
                exclude_country=user_country,
                threshold=th,
            )
            if result:
                dish, similarity = result
                logger.info(
                    f"Found in other country '{dish.country}': {dish.dish_name} "
                    f"(similarity: {similarity:.3f}, threshold: {th:.2f})"
                )
                return SearchResult(
                    dish=dish,
                    similarity=similarity,
                    from_user_country=False,
                )
        
        logger.info("No match found in any country")
        return None

    async def _vector_search(
        self,
        query_embedding: List[float],
        country: Optional[str] = None,
        exclude_country: Optional[str] = None,
        threshold: float = 0.6,
    ) -> Optional[Tuple[Dish, float]]:
        """
        Perform vector similarity search.
        
        Args:
            query_embedding: Query vector
            country: Specific country to search in (optional)
            exclude_country: Country to exclude (optional)
            threshold: Minimum similarity threshold
            
        Returns:
            Tuple of (Dish, similarity_score) or None
        """
        # Calculate cosine similarity (1 - cosine_distance)
        similarity_expr = (1 - Dish.embedding.cosine_distance(query_embedding)).label("similarity")
        
        # Build query
        query = select(Dish, similarity_expr).where(similarity_expr >= float(threshold))
        
        # Apply country filters
        if country:
            query = query.where(func.lower(Dish.country) == country.lower())
        if exclude_country:
            query = query.where(func.lower(Dish.country) != exclude_country.lower())
        
        # Order by similarity and get top result
        query = query.order_by(similarity_expr.desc()).limit(1)
        
        # Execute query
        result = await self.db.execute(query)
        row = result.first()
        
        if row:
            dish, similarity = row
            return dish, float(similarity)
        
        return None

    async def search_top_k(
        self,
        query_embedding: List[float],
        k: int = 10,
        country: Optional[str] = None,
        threshold: Optional[float] = None,
    ) -> List[Tuple[Dish, float]]:
        """
        Get top K most similar dishes.
        
        Args:
            query_embedding: Query vector
            k: Number of results to return
            country: Filter by country (optional)
            threshold: Minimum similarity threshold (optional)
            
        Returns:
            List of (Dish, similarity_score) tuples
        """
        base_threshold = threshold if threshold is not None else 0.0
        
        similarity_expr = (1 - Dish.embedding.cosine_distance(query_embedding)).label("similarity")
        
        query = select(Dish, similarity_expr).where(similarity_expr >= float(base_threshold))
        
        if country:
            query = query.where(func.lower(Dish.country) == country.lower())
        
        query = query.order_by(similarity_expr.desc()).limit(k)
        
        result = await self.db.execute(query)
        return [(dish, float(sim)) for dish, sim in result.all()]

    # ============================================================
    # CRUD Operations
    # ============================================================

    async def get_by_id(self, dish_id: int) -> Optional[Dish]:
        """Get dish by ID."""
        query = select(Dish).where(Dish.id == dish_id)
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def get_by_name_and_country(
        self, 
        dish_name: str, 
        country: str
    ) -> Optional[Dish]:
        """Get dish by exact name and country match."""
        query = select(Dish).where(
            func.lower(Dish.dish_name) == dish_name.lower(),
            func.lower(Dish.country) == country.lower(),
        )
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def get_all(
        self, 
        country: Optional[str] = None, 
        skip: int = 0, 
        limit: int = 100
    ) -> List[Dish]:
        """Get all dishes with optional country filter and pagination."""
        query = select(Dish)
        
        if country:
            query = query.where(func.lower(Dish.country) == country.lower())
        
        query = query.offset(skip).limit(limit)
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_all_countries(self) -> List[str]:
        """Get list of all unique countries."""
        query = select(Dish.country).distinct().order_by(Dish.country)
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def create(self, dish_data: Dict) -> Dish:
        """Create a new dish."""
        dish = Dish(**dish_data)
        self.db.add(dish)
        await self.db.flush()
        return dish

    async def update(self, dish_id: int, dish_data: Dict) -> Optional[Dish]:
        """Update an existing dish."""
        query = select(Dish).where(Dish.id == dish_id)
        result = await self.db.execute(query)
        dish = result.scalar_one_or_none()
        
        if dish:
            for key, value in dish_data.items():
                setattr(dish, key, value)
            await self.db.flush()
        
        return dish

    async def delete(self, dish_id: int) -> bool:
        """Delete a dish by ID."""
        query = select(Dish).where(Dish.id == dish_id)
        result = await self.db.execute(query)
        dish = result.scalar_one_or_none()
        
        if dish:
            await self.db.delete(dish)  # Note: delete is sync in SQLAlchemy
            await self.db.flush()
            return True
        
        return False

    async def count(self, country: Optional[str] = None) -> int:
        """Count total dishes, optionally filtered by country."""
        query = select(func.count(Dish.id))
        
        if country:
            query = query.where(func.lower(Dish.country) == country.lower())
        
        result = await self.db.execute(query)
        return result.scalar_one()

