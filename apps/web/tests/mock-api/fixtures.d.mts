// Types for the plain-JS test doubles (kept loose on purpose).
/* eslint-disable @typescript-eslint/no-explicit-any */
export const NOW: string;
export const PASSWORD: string;
export const JOBS: any[];
export const AGAIN: any;
export const COMPANIES: any[];
export function jobId(n: number): string;
export function companyId(n: number): string;
export function detail(summary: any): any;
export function account(email: string): any;
export function profile(): any;
export function matching(status?: string): any;
export function preference(id: string, body: any, options?: any): any;
export function recommendation(summary: any, score: number): any;
export function places(pref: any, count: (place: string) => number): any;
export function matchDetail(summary: any, preferenceId: string): any;
export function alertSettings(overrides?: any): any;
export function notification(n: number, kind?: string, changes?: string[]): any;
export function telegramStatus(linked: boolean): any;
export const ADMIN_TOKEN: string;
export const READINESS: any[];
export const COVERAGE: any;
export const COVERAGE_NOT_MEASURABLE: any;
export const QUALITY: any;
export const RUNS: any[];
