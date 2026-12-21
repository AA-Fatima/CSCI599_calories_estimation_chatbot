import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { CountryService } from '../../services/country.service';
import { UserService } from '../../services/user.service';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatAutocompleteModule } from '@angular/material/autocomplete'; 
@Component({
  selector: 'app-landing',
  standalone: true,
  imports: [CommonModule, FormsModule, MatFormFieldModule, MatInputModule, MatAutocompleteModule],
  templateUrl: './landing.component.html',
  styleUrl: './landing.component.scss'
})
export class LandingComponent implements OnInit {
  countries: string[] = [];
  selectedCountry: string = '';
  loading = false;
  starting = false;
  startError = '';
  features = [
    { icon: '🍽️', title: 'Arabic Cuisine', description: 'Specialized in dishes from Lebanon, Egypt, Saudi Arabia, and more' }, 
    { icon: '🌍', title: 'Smart AI', description: 'Understands English, Arabic, and Franco-Arabic (Arabizi)' },
    { icon: '📊', title: 'Accurate Data', description: 'Based on USDA database and verified nutritional information' },
    { icon: '✏️', title: 'Detailed Breakdown', description: 'Show nutritional information and detailed ingredients' }
  ];
  constructor(
    private countryService: CountryService,
    private userService: UserService,
    private router: Router
  ) {}

  ngOnInit() {
    this.selectedCountry = this.userService.country ?? '';
    this.loadCountries();
  }

  loadCountries() {
    this.loading = true;
    this.countryService.getCountries().subscribe({
      next: (response) => {
        this.countries = response.countries;
        this.loading = false;
      },
      error: (error) => {
        console.error('Error loading countries:', error);
        this.loading = false;
      }
    });
  }
get filteredCountries(): string[] {
  return this.countries.filter(country =>
    country.toLowerCase().includes(this.selectedCountry.toLowerCase())
  );
}

  /** Creates this browser's user on the first visit (or updates its country), then chats. */
  startChat() {
    const country = this.selectedCountry.trim();
    if (!country || this.starting) return;
    this.starting = true;
    this.startError = '';
    this.userService.ensureUser(country).subscribe({
      next: () => {
        this.starting = false;
        this.router.navigate(['/chatbot'], { queryParams: { country } });
      },
      error: (error) => {
        console.error('Error creating user:', error);
        this.starting = false;
        this.startError = 'Could not reach the server. Please try again.';
      }
    });
  }
}
