import { Component } from '@angular/core';
import { RouterLink, RouterLinkActive } from '@angular/router';
import { UserService } from '../../services/user.service';

/** Chat / Today / Profile tabs, shown in each page's header. */
@Component({
  selector: 'app-nav',
  standalone: true,
  imports: [RouterLink, RouterLinkActive],
  template: `
    <nav class="tabs">
      <a routerLink="/chatbot" [queryParams]="{ country: country }" routerLinkActive="active">💬 <span>Chat</span></a>
      <a routerLink="/today" routerLinkActive="active">📅 <span>Today</span></a>
      <a routerLink="/profile" routerLinkActive="active">👤 <span>Profile</span></a>
    </nav>
  `,
  styles: [`
    .tabs { display: flex; gap: 4px; background: #eef2f0; border-radius: 20px; padding: 3px; }
    a {
      padding: 6px 12px; border-radius: 16px; text-decoration: none; color: var(--text-dark);
      font-size: 0.85rem; white-space: nowrap;
    }
    a.active { background: linear-gradient(135deg, var(--primary-color), var(--secondary-color)); color: white; }
    @media (max-width: 480px) { a { padding: 6px 9px; } a span { font-size: 0.75rem; } }
  `]
})
export class NavComponent {
  constructor(private users: UserService) {}

  get country(): string | null {
    return this.users.country;
  }
}
