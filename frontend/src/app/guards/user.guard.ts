import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { UserService } from '../services/user.service';

/** Chat / Today / Profile need a user: without one, go to the landing page (pick a country). */
export const userGuard: CanActivateFn = () => {
  const users = inject(UserService);
  return users.userId && users.country ? true : inject(Router).createUrlTree(['/']);
};
