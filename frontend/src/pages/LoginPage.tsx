import { Lock, ServerCog } from "lucide-react";
import { useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import { ThemeLangBar } from "../components/ThemeLangBar";
import { useI18n } from "../i18n";

export function LoginPage({
  initialized,
  appName,
  onSuccess,
}: {
  initialized: boolean;
  appName: string;
  onSuccess: () => void;
}) {
  const { t } = useI18n();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (!initialized && password.length < 6) {
      setError(t.auth.minLen);
      return;
    }
    if (!initialized && password !== confirm) {
      setError(t.auth.mismatch);
      return;
    }
    setBusy(true);
    try {
      await apiFetch(initialized ? "/api/auth/login" : "/api/auth/setup", {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), password }),
      });
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-stage">
      <form className="auth-card" onSubmit={onSubmit}>
        <div className="card-header">
          <div className="brand-row" style={{ paddingInline: 0 }}>
            <div className="brand-mark" aria-hidden="true">
              {initialized ? <Lock size={17} /> : <ServerCog size={17} />}
            </div>
            <div>
              <h1 style={{ fontSize: "1.1rem", fontWeight: 700 }}>
                {initialized ? t.auth.loginTitle : t.auth.createTitle}
              </h1>
              <div className="brand-sub">{appName}</div>
            </div>
          </div>

          <ThemeLangBar />
        </div>

        <p className="page-sub">{initialized ? t.auth.loginSub : t.auth.createSub}</p>

        <div className="field">
          <label htmlFor="auth-user">{t.auth.username}</label>
          <input
            id="auth-user"
            className="input"
            autoComplete="username"
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="auth-pass">{t.auth.password}</label>
          <input
            id="auth-pass"
            type="password"
            className="input"
            autoComplete={initialized ? "current-password" : "new-password"}
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>

        {!initialized && (
          <div className="field">
            <label htmlFor="auth-confirm">{t.auth.confirmPassword}</label>
            <input
              id="auth-confirm"
              type="password"
              className="input"
              autoComplete="new-password"
              required
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </div>
        )}

        {error && (
          <div role="alert" className="badge badge-danger" style={{ borderRadius: "var(--radius-sm)", padding: "0.5rem 0.75rem" }}>
            {error}
          </div>
        )}

        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? t.common.loading : initialized ? t.auth.loginBtn : t.auth.createBtn}
        </button>
      </form>
    </div>
  );
}
