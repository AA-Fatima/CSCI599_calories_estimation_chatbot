import { Injectable } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Observable, catchError, map, of, switchMap, tap, throwError } from 'rxjs';
import { environment } from '../../environments/environment';
import { ChatItem } from '../models/chat.model';
import { Day, Meal, MealDetect, MealEntry, MealLogIn, Profile, User } from '../models/user.model';

const ID_KEY = 'nutriarab_user_id';
const COUNTRY_KEY = 'nutriarab_country';

/** Only matched / estimated foods have nutrition and can be logged. */
export function loggableItems(items: ChatItem[] | undefined): ChatItem[] {
  return (items ?? []).filter(i => (i.status === 'matched' || i.status === 'estimated') && !!i.totals);
}

/**
 * The anonymous user of this browser. The id is kept in localStorage and sent as X-User-Id
 * (see userIdInterceptor). DEVELOPMENT ONLY: the id works like a password; real auth is
 * required before any deployment (CLAUDE.md, Stage 2).
 */
@Injectable({ providedIn: 'root' })
export class UserService {
  private api = environment.apiUrl;

  constructor(private http: HttpClient) {}

  get userId(): string | null {
    return localStorage.getItem(ID_KEY);
  }

  get country(): string | null {
    return localStorage.getItem(COUNTRY_KEY);
  }

  static timeZone(): string | null {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
    } catch {
      return null;
    }
  }

  /** First visit: create the user; later: keep it, updating the country if it changed.
   *  An id the server no longer knows (401, e.g. a rebuilt database) is replaced. */
  ensureUser(country: string): Observable<User> {
    const create = () =>
      this.http.post<User>(`${this.api}/users`, { country, timezone: UserService.timeZone() });
    const existing = this.userId
      ? this.getMe().pipe(
          switchMap(u => (u.country === country ? of(u) : this.http.patch<User>(`${this.api}/users/me`, { country }))),
          catchError((e: HttpErrorResponse) => (e.status === 401 ? create() : throwError(() => e)))
        )
      : create();
    return existing.pipe(
      tap(u => {
        localStorage.setItem(ID_KEY, u.user_id);
        localStorage.setItem(COUNTRY_KEY, u.country ?? country);
      })
    );
  }

  getMe(): Observable<User> {
    return this.http.get<User>(`${this.api}/users/me`);
  }

  saveProfile(p: Profile): Observable<User> {
    return this.http.put<User>(`${this.api}/users/me/profile`, p);
  }

  getDay(day?: string): Observable<Day> {
    const params: Record<string, string> = day ? { day } : {};
    return this.http.get<Day>(`${this.api}/users/me/day`, { params });
  }

  detectMeal(body: MealLogIn): Observable<MealDetect> {
    return this.http.post<MealDetect>(`${this.api}/meals/detect`, body);
  }

  logMeal(body: MealLogIn): Observable<MealEntry> {
    return this.http.post<MealEntry>(`${this.api}/meals`, body);
  }

  changeMeal(id: number, meal: Meal): Observable<MealEntry> {
    return this.http.patch<MealEntry>(`${this.api}/meals/${id}`, { meal });
  }

  deleteEntry(id: number): Observable<void> {
    return this.http.delete<void>(`${this.api}/meals/${id}`).pipe(map(() => undefined));
  }
}
