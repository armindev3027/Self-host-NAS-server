import { Eye, EyeOff } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError, apiFetch } from "../api/client";
import { SquircleIcon } from "../components/SquircleIcon";
import { ThemeLangBar } from "../components/ThemeLangBar";
import { useI18n } from "../i18n";

export function LoginPage({
  initialized,
  setupTokenRequired = false,
  appName,
  onSuccess,
}: {
  initialized: boolean;
  setupTokenRequired?: boolean;
  appName: string;
  onSuccess: () => void;
}) {
  const { t, lang } = useI18n();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [setupToken, setSetupToken] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get("setup") || "");
  useEffect(() => {
    const values = new URLSearchParams(window.location.hash.slice(1));
    if (values.has("setup")) {
      values.delete("setup");
      window.history.replaceState(null, "", window.location.pathname + window.location.search + (values.toString() ? "#" + values.toString() : ""));
    }
  }, []);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (!initialized && password.length < 12) {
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
        body: JSON.stringify({ username: username.trim(), password, ...(!initialized && setupTokenRequired ? { setup_token: setupToken.replace(/[\s-]/g, "").toLowerCase() } : {}) }),
      });
      onSuccess();
    } catch (err) {
      if (!initialized && setupTokenRequired && err instanceof ApiError && err.status === 403) {
        setError(lang === "fa"
          ? "کد نصب درست نیست. لینک یا کدی را که در پایان نصب چاپ شد دوباره وارد کنید. برای دیدن دوبارهٔ کد روی سرور بزنید: sudo cat /etc/selfhost-nas/setup-token"
          : "The installation code is not correct. Use the link or code printed at the end of installation. To show it again, run on the server: sudo cat /etc/selfhost-nas/setup-token");
        return;
      }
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
            <SquircleIcon kind={initialized ? "samba" : "files"} size={21} />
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
        {!initialized && setupTokenRequired && <div className="field">
          <label htmlFor="auth-setup-token">{lang === "fa" ? "کد نصب" : "Installation code"}</label>
          <input id="auth-setup-token" className="input" type="text" dir="ltr" autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} style={{ fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" }} value={setupToken} maxLength={128} required onChange={e => setSetupToken(e.target.value)} />
          <p className="field-hint">{lang === "fa" ? "لینک خصوصی انتهای نصب، این کد را خودکار وارد می‌کند. اگر دستی وارد می‌کنید، فاصله و خط تیره مهم نیست. برای دیدن دوبارهٔ کد روی سرور بزنید: sudo cat /etc/selfhost-nas/setup-token — کد فقط برای ساخت اولین حساب است و نباید آن را منتشر کنید." : "The private link at the end of installation fills this code. If you type it, spaces and dashes are ignored. To show it again, run on the server: sudo cat /etc/selfhost-nas/setup-token. It only creates the first owner; keep it private."}</p>
        </div>}

        <div className="field">
          <label htmlFor="auth-user">{t.auth.username}</label>
          <input
            id="auth-user"
            dir="ltr"
            className="input"
            autoComplete="username"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="auth-pass">{t.auth.password}</label>
          {!initialized && <span className="field-hint">{t.auth.minLen}</span>}
          <div className="pass-wrap">
            <input
              id="auth-pass"
              type={showPass ? "text" : "password"}
              className="input"
              autoComplete={initialized ? "current-password" : "new-password"}
              required
              minLength={initialized ? undefined : 12}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <button
              type="button"
              className="pass-eye"
              aria-pressed={showPass}
              aria-label={showPass ? "Hide password" : "Show password"}
              onClick={() => setShowPass((v) => !v)}
            >
              {showPass ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
            </button>
          </div>
        </div>

        {!initialized && (
          <div className="field">
            <label htmlFor="auth-confirm">{t.auth.confirmPassword}</label>
            <input
              id="auth-confirm"
              type={showPass ? "text" : "password"}
              className="input"
              autoComplete="new-password"
              required
              minLength={12}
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
