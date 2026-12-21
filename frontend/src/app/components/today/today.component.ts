import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { Day, MEALS, Meal, MealEntry, MealGap, MacroGap } from '../../models/user.model';
import { UserService } from '../../services/user.service';
import { NavComponent } from '../nav/nav.component';

const MACRO_ROWS: { key: 'calories' | 'protein' | 'carbs' | 'fat'; label: string; unit: string }[] = [
  { key: 'calories', label: 'Calories', unit: 'kcal' },
  { key: 'protein', label: 'Protein', unit: 'g' },
  { key: 'carbs', label: 'Carbs', unit: 'g' },
  { key: 'fat', label: 'Fat', unit: 'g' },
];

// Neutral wording on purpose (no guilt), as in app/services/gap.py.
const MEAL_STATUS: Record<MealGap['status'], string> = {
  logged: 'logged',
  small: 'lighter than usual',
  pending: 'coming up',
  missing: 'not logged',
  none: '',
};

const DAY_STATUS: Record<string, string> = {
  in_progress: 'Day in progress',
  under: 'Under your target',
  on_target: 'On target',
  over: 'Above your target',
};

/** YYYY-MM-DD plus n days (calendar arithmetic, no time zone involved). */
export function shiftDay(day: string, n: number): string {
  const [y, m, d] = day.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + n));
  return t.toISOString().slice(0, 10);
}

@Component({
  selector: 'app-today',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, NavComponent],
  templateUrl: './today.component.html',
  styleUrl: './today.component.scss'
})
export class TodayComponent implements OnInit {
  meals = MEALS;
  macroRows = MACRO_ROWS;
  day: Day | null = null;
  today = ''; // the user's today, as the server says (their time zone)
  loading = true;
  error = '';
  busy = new Set<number>(); // entries being changed / deleted

  constructor(private users: UserService) {}

  ngOnInit(): void {
    this.load();
  }

  load(day?: string): void {
    this.loading = true;
    this.error = '';
    this.users.getDay(day).subscribe({
      next: d => {
        this.day = d;
        if (!day) this.today = d.date;
        this.loading = false;
      },
      error: () => {
        this.error = 'Could not load the day. Please try again.';
        this.loading = false;
      }
    });
  }

  go(n: number): void {
    if (!this.day) return;
    const next = shiftDay(this.day.date, n);
    if (this.today && next > this.today) return;
    this.load(next === this.today ? undefined : next);
  }

  get isToday(): boolean {
    return !!this.day && this.day.date === this.today;
  }

  macro(key: 'calories' | 'protein' | 'carbs' | 'fat'): MacroGap | null {
    return this.day?.gap?.macros[key] ?? null;
  }

  barWidth(g: MacroGap): number {
    return Math.max(0, Math.min(100, g.percent));
  }

  dayStatus(): string {
    return DAY_STATUS[this.day?.gap?.status ?? ''] ?? '';
  }

  mealGap(meal: Meal): MealGap | undefined {
    return this.day?.gap?.meals.find(m => m.meal === meal);
  }

  mealStatus(meal: Meal): string {
    const g = this.mealGap(meal);
    return g ? MEAL_STATUS[g.status] : '';
  }

  entriesOf(meal: Meal | null): MealEntry[] {
    return (this.day?.log.entries ?? []).filter(e => e.meal === meal);
  }

  /** Meals worth a section: the four meals, plus "not assigned" only when it has entries. */
  get unassigned(): MealEntry[] {
    return this.entriesOf(null);
  }

  itemNames(e: MealEntry): string {
    return e.items.map(i => i.matched_name || i.name).join(', ');
  }

  changeMeal(e: MealEntry, meal: Meal): void {
    if (meal === e.meal) return;
    this.busy.add(e.id);
    this.users.changeMeal(e.id, meal).subscribe({
      next: () => {
        this.busy.delete(e.id);
        this.reload();
      },
      error: () => {
        this.busy.delete(e.id);
        this.error = 'Could not change the meal.';
      }
    });
  }

  remove(e: MealEntry): void {
    if (!confirm(`Delete "${this.itemNames(e)}" from your log?`)) return;
    this.busy.add(e.id);
    this.users.deleteEntry(e.id).subscribe({
      next: () => {
        this.busy.delete(e.id);
        this.reload();
      },
      error: () => {
        this.busy.delete(e.id);
        this.error = 'Could not delete it.';
      }
    });
  }

  private reload(): void {
    this.load(this.isToday ? undefined : this.day?.date);
  }
}
