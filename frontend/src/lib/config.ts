// Central place for environment-dependent settings.
// Override the API address with VITE_API_URL in frontend/.env.local if the
// backend isn't on localhost:8000.
export const API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000"

// Placeholder product name shown in the top bar — change to your own brand.
export const APP_NAME = "SmartInvoice"

export const TOKEN_KEY = "token"
