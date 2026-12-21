export interface Ingredient {
  name: string;
  weight_g: number;
  usda_fdc_id?: number;
  calories: number;
  carbs: number;
  protein: number;
  fat: number;
}

export interface NutritionTotals {
  calories: number;
  carbs: number;
  protein: number;
  fat: number;
}

export interface ChatMessage {
  message: string;
  session_id?: string;
  country?: string;
}

/** A dish or food the user can pick ("which one?" / "did you mean"). */
export interface FoodOption {
  id: string; // "D<dish id>" or "U<fdc id>"
  name: string;
  country?: string | null;
  calories?: number | null;
}

export interface AppliedModification {
  action: 'add' | 'remove' | 'extra' | 'less';
  target: string;
  amount?: number | null;
  unit?: string | null;
  applied?: boolean;
  ingredients?: string[];
}

/** One food of the message (v2 pipeline). */
export interface ChatItem {
  text: string; // the user's own words
  name: string;
  status: 'matched' | 'estimated' | 'ask' | 'error';
  source?: 'dish' | 'usda' | 'recipe' | null;
  match_id?: string | null;
  matched_name?: string | null;
  country?: string | null;
  family?: string | null;
  method?: string | null;
  quantity?: number | null;
  unit?: string | null;
  servings?: number | null;
  grams?: number | null;
  ingredients: Ingredient[];
  totals?: NutritionTotals | null;
  options: FoodOption[];
  modifications: AppliedModification[];
  assumptions: string[];
}

export interface ChatResponse {
  session_id: string;
  dish_name: string;
  dish_name_arabic?: string;
  ingredients: Ingredient[];
  totals: NutritionTotals;
  source: 'dataset' | 'ai_estimated';
  message: string;
  // v2 pipeline (absent from the old pipeline's answers)
  status?: 'ok' | 'ask' | 'not_food' | 'error';
  items?: ChatItem[];
  meal?: string | null;
  assumptions?: string[];
}

/** "Log it" on one answer: detect the meal → the user confirms or changes it → logged. */
export interface LogState {
  phase: 'detecting' | 'choosing' | 'saving' | 'logged' | 'error';
  meal: string | null; // selected meal
  detected?: { meal: string; source: string; needs_confirmation: boolean } | null;
  loggedKcal?: number;
  error?: string;
}

export interface Message {
  type: 'user' | 'bot';
  content: string;
  response?: ChatResponse;
  timestamp: Date;
  query?: string; // bot answers: the user's message they answer
  log?: LogState;
}
