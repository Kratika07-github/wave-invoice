// Auth now lives in a shared React context (auth-context.tsx). This file is
// kept so existing `import { useAuth } from "@/lib/auth"` imports still work.
export { AuthProvider, useAuth } from "./auth-context"
export type { CurrentUser } from "./auth-context"
