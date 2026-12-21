import { ChatItem, Ingredient, NutritionTotals } from './chat.model';

export type Sex = 'female' | 'male';
export type ActivityLevel = 'sedentary' | 'light' | 'moderate' | 'active' | 'very_active';
export type Goal = 'lose' | 'maintain' | 'gain';
export type Meal = 'breakfast' | 'lunch' | 'dinner' | 'snack';

export const MEALS: Meal[] = ['breakfast', 'lunch', 'dinner', 'snack'];

export interface Profile {
  sex: Sex;
  birth_date: string; // YYYY-MM-DD
  height_cm: number;
  weight_kg: number;
  activity_level: ActivityLevel;
  goal: Goal;
  updated_at?: string;
}

export interface Targets {
  age: number;
  bmi: number;
  bmi_category: string;
  bmr: number;
  tdee: number;
  calories: number;
  protein_g: number;
  fat_g: number;
  carbs_g: number;
  notes: string[];
  estimate_note: string;
}

export interface User {
  user_id: string;
  country: string | null;
  timezone: string | null;
  created_at: string;
  profile: Profile | null;
  targets: Targets | null;
}

export interface MealLogIn {
  items: ChatItem[];
  message?: string | null;
  session_id?: string | null;
  meal?: Meal | null; // only when the user chose it (becomes a label)
  parsed_meal?: string | null;
}

export interface MealDetect {
  meal: Meal;
  source: 'user' | 'keyword' | 'parse' | 'model' | 'time_rule';
  confidence: number | null;
  needs_confirmation: boolean;
}

export interface MealItem {
  text: string;
  name: string;
  status: string;
  source: string | null;
  matched_name: string | null;
  servings: number | null;
  grams: number | null;
  totals: NutritionTotals;
  ingredients: Ingredient[];
  assumptions: string[];
}

export interface MealEntry {
  id: number;
  eaten_at: string;
  local_date: string;
  meal: Meal | null;
  meal_source: string | null;
  meal_confidence: number | null;
  meal_needs_confirmation: boolean;
  message: string | null;
  totals: NutritionTotals;
  items: MealItem[];
}

export interface MacroGap {
  target: number;
  eaten: number;
  remaining: number;
  percent: number;
}

export interface MealGap {
  meal: Meal;
  status: 'logged' | 'small' | 'pending' | 'missing' | 'none';
  eaten_kcal: number;
  expected_kcal: number;
  window: [number, number] | null;
}

export interface DayGap {
  date: string;
  state: 'in_progress' | 'final';
  status: 'in_progress' | 'under' | 'on_target' | 'over';
  macros: Record<'calories' | 'protein' | 'carbs' | 'fat', MacroGap>;
  meals: MealGap[];
  excess: boolean;
  suggest_food: boolean;
  activity: { name: string; met: number; minutes: number; kcal: number } | null;
  notes: string[];
}

export interface Day {
  date: string;
  log: { date: string; entries: MealEntry[]; totals: NutritionTotals };
  targets: Targets | null;
  gap: DayGap | null;
  notes: string[];
}
