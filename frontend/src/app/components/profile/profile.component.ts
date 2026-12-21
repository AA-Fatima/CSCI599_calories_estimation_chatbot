import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule, NgForm } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';
import { ActivityLevel, Goal, Profile, Sex, Targets } from '../../models/user.model';
import { UserService } from '../../services/user.service';
import { NavComponent } from '../nav/nav.component';

/** Same ranges as the API (app/models/user_schemas.py); adults only (targets need age ≥ 18). */
export const LIMITS = { height: [100, 250], weight: [25, 350], minAge: 18, maxAge: 120 };

@Component({
  selector: 'app-profile',
  standalone: true,
  imports: [CommonModule, FormsModule, NavComponent],
  templateUrl: './profile.component.html',
  styleUrl: './profile.component.scss'
})
export class ProfileComponent implements OnInit {
  limits = LIMITS;
  sexes: { value: Sex; label: string }[] = [
    { value: 'female', label: 'Female' },
    { value: 'male', label: 'Male' },
  ];
  activities: { value: ActivityLevel; label: string }[] = [
    { value: 'sedentary', label: 'Sedentary (little or no exercise)' },
    { value: 'light', label: 'Light (1–3 days a week)' },
    { value: 'moderate', label: 'Moderate (3–5 days a week)' },
    { value: 'active', label: 'Active (6–7 days a week)' },
    { value: 'very_active', label: 'Very active (hard exercise, physical job)' },
  ];
  goals: { value: Goal; label: string }[] = [
    { value: 'lose', label: 'Lose weight' },
    { value: 'maintain', label: 'Keep my weight' },
    { value: 'gain', label: 'Gain weight' },
  ];

  form: Partial<Profile> = { goal: 'maintain' };
  targets: Targets | null = null;
  loading = true;
  saving = false;
  saved = false;
  error = '';

  constructor(private users: UserService) {}

  ngOnInit(): void {
    this.users.getMe().subscribe({
      next: u => {
        if (u.profile) {
          const { updated_at, ...p } = u.profile;
          this.form = p;
        }
        this.targets = u.targets;
        this.loading = false;
      },
      error: () => {
        this.error = 'Could not load your profile.';
        this.loading = false;
      }
    });
  }

  /** The latest birth date allowed (18 years ago), for the date picker. */
  get maxBirthDate(): string {
    const d = new Date();
    d.setFullYear(d.getFullYear() - LIMITS.minAge);
    return d.toISOString().slice(0, 10);
  }

  get minBirthDate(): string {
    const d = new Date();
    d.setFullYear(d.getFullYear() - LIMITS.maxAge);
    return d.toISOString().slice(0, 10);
  }

  save(f: NgForm): void {
    if (f.invalid || this.saving) return;
    this.saving = true;
    this.saved = false;
    this.error = '';
    this.users.saveProfile(this.form as Profile).subscribe({
      next: u => {
        this.targets = u.targets;
        this.saving = false;
        this.saved = true;
      },
      error: (e: HttpErrorResponse) => {
        this.saving = false;
        this.error = e.status === 422 ? this.detail(e) : 'Could not save. Please try again.';
      }
    });
  }

  private detail(e: HttpErrorResponse): string {
    const d = e.error?.detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d) && d.length) return d.map((x: any) => x.msg).join('; ');
    return 'Please check the values.';
  }

  bmiLabel(c: string): string {
    return c.replace('_', ' ');
  }
}
