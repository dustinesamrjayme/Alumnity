import { Component, inject, signal } from '@angular/core';
import { TitleCasePipe } from '@angular/common';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router } from '@angular/router';
import { IonContent, ToastController, AlertController } from '@ionic/angular/standalone';
import { AuthService } from '../../../core/repositories/auth.service';
import { CheckInService } from '../../../core/repositories/checkin.service';
import { StorageService } from '../../../core/storage.service';
import { Department, Program } from '../../../core/models';

const PROGRAMS_BY_DEPARTMENT: Record<Department, Program[]> = {
  CEIT: ['BSIT', 'BSCE', 'BSEE'],
  CABA: ['BSA', 'BSBA FM', 'BSBA HRDM', 'BSBA MM'],
  COED: ['BECED', 'BSED English', 'BSED Filipino', 'BSED Mathematics', 'BSED Science', 'BSED Social Studies'],
  CPAG: ['BSPA'],
  CAS:  ['BAC', 'BSP', 'BSSW'],
};

const DEPARTMENTS = Object.keys(PROGRAMS_BY_DEPARTMENT) as Department[];

const NAME_MAX = 30;
const PHONE_MAX = 11;
const NAME_PATTERN = /^\p{L}[\p{L} ]*$/u; // starts with a letter, then letters and spaces
const PHONE_PATTERN = /^\d+$/;            // digits only

@Component({
  selector: 'app-profile',
  standalone: true,
  imports: [IonContent, ReactiveFormsModule, TitleCasePipe],
  templateUrl: './profile.page.html',
  styleUrl: './profile.page.scss',
})
export class ProfilePage {
  auth = inject(AuthService);
  private checkIn = inject(CheckInService);
  private storage = inject(StorageService);
  private router = inject(Router);
  private toastCtrl = inject(ToastController);
  private alertCtrl = inject(AlertController);

  readonly nameMax = NAME_MAX;
  readonly phoneMax = PHONE_MAX;
  readonly departments = DEPARTMENTS;
  readonly busy = signal(false);
  readonly currentYear = new Date().getFullYear();
  readonly years = Array.from(
    { length: this.currentYear - 2002 + 1 },
    (_, i) => this.currentYear - i
  );

  form = inject(FormBuilder).nonNullable.group({
    first_name: ['', [Validators.required, Validators.maxLength(NAME_MAX), Validators.pattern(NAME_PATTERN)]],
    last_name: ['', [Validators.required, Validators.maxLength(NAME_MAX), Validators.pattern(NAME_PATTERN)]],
    email: [{ value: '', disabled: true }],
    phone: ['', [Validators.required, Validators.maxLength(PHONE_MAX), Validators.pattern(PHONE_PATTERN)]],
    department: ['CEIT' as Department, Validators.required],
    program: ['BSIT' as Program, Validators.required],
    batch: [this.currentYear, Validators.required],
  });

  get programs(): Program[] {
    return PROGRAMS_BY_DEPARTMENT[this.form.controls.department.value];
  }

  onDepartmentChange() {
    this.form.controls.program.setValue(this.programs[0]);
  }

  // Letters and spaces only, no leading space, max 30
  onNameInput(event: Event, field: 'first_name' | 'last_name') {
    const input = event.target as HTMLInputElement;
    const cleaned = input.value
      .replace(/[^\p{L} ]/gu, '')
      .replace(/^ +/, '')
      .slice(0, NAME_MAX);
    if (cleaned !== input.value) input.value = cleaned;
    this.form.controls[field].setValue(cleaned);
  }

  // Digits only, max 11
  onPhoneInput(event: Event) {
    const input = event.target as HTMLInputElement;
    const cleaned = input.value.replace(/\D/g, '').slice(0, PHONE_MAX);
    if (cleaned !== input.value) input.value = cleaned;
    this.form.controls.phone.setValue(cleaned);
  }

  constructor() {
    void this.hydrate();
  }

  private async hydrate() {
    await this.auth.ready();
    const u = this.auth.currentUser();
    if (!u) return;
    this.form.patchValue({
      first_name: u.first_name, last_name: u.last_name,
      email: u.email, phone: u.phone, department: u.department,
      program: u.program, batch: u.batch,
    });
  }

  // --- SAVE CHANGES ---
  async save() {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }

    const alert = await this.alertCtrl.create({
      header: 'Save Changes',
      message: 'Are you sure you want to update your profile details?',
      buttons: [
        { text: 'Cancel', role: 'cancel' },
        { text: 'Save', handler: () => { void this.executeSave(); } }
      ]
    });
    await alert.present();
  }

  private async executeSave() {
    this.busy.set(true);
    try {
      const { email: _e, ...changes } = this.form.getRawValue();
      changes.first_name = changes.first_name.trim().replace(/ {2,}/g, ' ');
      changes.last_name = changes.last_name.trim().replace(/ {2,}/g, ' ');
      await this.auth.updateProfile(changes);
      await this.toast('Profile saved.');
    } catch (e) {
      await this.toast((e as Error).message);
    } finally {
      this.busy.set(false);
    }
  }

  // --- LOGOUT ---
  async logout() {
    const alert = await this.alertCtrl.create({
      header: 'Log Out',
      message: 'Are you sure you want to log out?',
      buttons: [
        { text: 'Cancel', role: 'cancel' },
        { text: 'Log out', role: 'destructive', handler: () => { void this.executeLogout(); } }
      ]
    });
    await alert.present();
  }

  private async executeLogout() {
    if (this.checkIn.pendingCount() > 0) {
      const alert = await this.alertCtrl.create({
        header: 'Unsynced Data',
        message: `You have ${this.checkIn.pendingCount()} pending check-in(s). If you log out now, this data will be lost. Please go to the Sync page first.`,
        buttons: ['OK']
      });
      await alert.present();
      return;
    }

    await this.storage.clear();
    await this.auth.signOut();
    this.router.navigateByUrl('/login', { replaceUrl: true });
  }

  private async toast(message: string) {
    const t = await this.toastCtrl.create({ message, duration: 2200, position: 'bottom' });
    await t.present();
  }
}