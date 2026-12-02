import { AlertCircle, Database, Lock, Mail, PlayCircle, ShieldCheck, User } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { formatApiErrorDetail } from "../services/apiClient";
import { launchDemoAccount, loginAccount, registerAccount } from "../services/authApi";
import { useAuthStore } from "../stores/authStore";

interface LoginPageProps {
  initialMode?: "login" | "register";
}

function validatePasswordClient(password: string): string | null {
  if (password.length < 10) return "Password must be at least 10 characters long.";
  if (!/[a-z]/.test(password)) return "Include at least one lowercase letter.";
  if (!/[A-Z]/.test(password)) return "Include at least one uppercase letter.";
  if (!/[0-9]/.test(password)) return "Include at least one digit.";
  if (!/[^A-Za-z0-9]/.test(password)) return "Include at least one special character.";
  return null;
}

export function LoginPage({ initialMode = "login" }: LoginPageProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const setSession = useAuthStore((s) => s.setSession);

  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const mode = initialMode;

  const redirectTo =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || "/";

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    if (mode === "register") {
      const pwError = validatePasswordClient(password);
      if (pwError) {
        setErrorMessage(pwError);
        return;
      }
    }

    setSubmitting(true);
    try {
      const payload =
        mode === "login"
          ? await loginAccount({ email: email.trim(), password })
          : await registerAccount({
              email: email.trim(),
              full_name: fullName.trim(),
              password,
            });
      setSession(payload);
      navigate(redirectTo === "/login" || redirectTo === "/register" ? "/" : redirectTo, {
        replace: true,
      });
    } catch (err) {
      setErrorMessage(formatApiErrorDetail(err, "Authentication failed."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--ql-bg)] px-4 py-10 text-[var(--ql-text)]">
      <div className="w-full max-w-md space-y-6 rounded-xl border border-[var(--ql-border)] bg-[var(--ql-surface)] p-6 shadow-xl">
        <div className="flex items-center justify-between border-b border-[var(--ql-border)] pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-500/15 text-sky-400">
              <Database className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight">QueryLens</h1>
              <p className="text-[11px] text-[var(--ql-text-muted)]">
                SQL Performance & Execution Plan Platform
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-400">
            <ShieldCheck className="h-3 w-3" /> RLS + RBAC
          </span>
        </div>

        <div className="grid grid-cols-2 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-bg)] p-1 text-xs font-medium">
          <Link
            to="/login"
            onClick={() => setErrorMessage(null)}
            className={`rounded-md py-1.5 text-center transition-colors ${
              mode === "login"
                ? "bg-sky-500/20 text-sky-400"
                : "text-[var(--ql-text-muted)] hover:text-[var(--ql-text)]"
            }`}
          >
            Sign In
          </Link>
          <Link
            to="/register"
            onClick={() => setErrorMessage(null)}
            className={`rounded-md py-1.5 text-center transition-colors ${
              mode === "register"
                ? "bg-sky-500/20 text-sky-400"
                : "text-[var(--ql-text-muted)] hover:text-[var(--ql-text)]"
            }`}
          >
            Create Account
          </Link>
        </div>

        {errorMessage && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{errorMessage}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--ql-text-muted)]">Full Name</span>
              <div className="relative">
                <User className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-[var(--ql-text-muted)]" />
                <input
                  type="text"
                  required
                  minLength={2}
                  maxLength={120}
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Alex Rivera"
                  className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] py-2 pr-3 pl-8 text-xs text-[var(--ql-text)] focus:border-sky-500 focus:outline-none"
                />
              </div>
            </label>
          )}

          <label className="block space-y-1 text-xs">
            <span className="font-medium text-[var(--ql-text-muted)]">Email Address</span>
            <div className="relative">
              <Mail className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-[var(--ql-text-muted)]" />
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="developer@company.com"
                autoComplete="email"
                className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] py-2 pr-3 pl-8 text-xs text-[var(--ql-text)] focus:border-sky-500 focus:outline-none"
              />
            </div>
          </label>

          <label className="block space-y-1 text-xs">
            <span className="font-medium text-[var(--ql-text-muted)]">Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-[var(--ql-text-muted)]" />
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                className="w-full rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] py-2 pr-3 pl-8 text-xs text-[var(--ql-text)] focus:border-sky-500 focus:outline-none"
              />
            </div>
            {mode === "register" && (
              <p className="text-[11px] text-[var(--ql-text-muted)]">
                Minimum 10 characters including uppercase, lowercase, digit, and symbol.
              </p>
            )}
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-sky-600 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting
              ? mode === "login"
                ? "Signing in..."
                : "Creating account..."
              : mode === "login"
                ? "Sign In to QueryLens"
                : "Create Account & Workspace"}
          </button>
        </form>

        <div className="border-t border-[var(--ql-border)] pt-4">
          <button
            type="button"
            disabled={submitting}
            onClick={async () => {
              setErrorMessage(null);
              setSubmitting(true);
              try {
                const demoSession = await launchDemoAccount();
                setSession(demoSession);
                navigate("/", { replace: true });
              } catch (err) {
                setErrorMessage(formatApiErrorDetail(err, "Unable to start demo workspace."));
              } finally {
                setSubmitting(false);
              }
            }}
            className="flex w-full items-center justify-center gap-2 rounded-md border border-sky-500/40 bg-sky-500/10 px-4 py-2 text-xs font-semibold text-sky-300 transition-colors hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <PlayCircle className="h-4 w-4" />
            Explore Guided Demo Workspace
          </button>
          <p className="mt-2 text-center text-[11px] text-[var(--ql-text-muted)]">
            Creates an isolated sandboxed demo workspace pre-loaded with synthetic benchmark
            tables, plans, and R1–R10 recommendations. Destructive actions stay disabled.
          </p>
        </div>
      </div>
    </div>
  );
}
