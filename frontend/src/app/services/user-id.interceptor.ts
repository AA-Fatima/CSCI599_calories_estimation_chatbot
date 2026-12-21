import { HttpInterceptorFn } from '@angular/common/http';
import { environment } from '../../environments/environment';

/** Adds X-User-Id (development only, see UserService) to calls to our API. */
export const userIdInterceptor: HttpInterceptorFn = (req, next) => {
  const id = localStorage.getItem('nutriarab_user_id');
  if (!id || !req.url.startsWith(environment.apiUrl)) {
    return next(req);
  }
  return next(req.clone({ setHeaders: { 'X-User-Id': id } }));
};
