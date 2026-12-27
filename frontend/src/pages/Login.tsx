import { useState } from "react";
import { onAndroid, siteLink } from "../android";
import { api, type Config, type User } from "../api";
import { Field, Form, PasswordField } from "../ui";

type Step = "password" | "code" | "forgot" | "sent" | "signup" | "email" | "approval" | "first";
type Answer = User | { two_step_needed: true } | { waiting_for: "email" | "approval" };

export default function Login({ config, notice, onDone }: { config: Config; notice?: string; onDone: (u: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [step, setStep] = useState<Step>(config.needs_first_admin ? "first" : "password");
  const [note, setNote] = useState("");
  const demo = config.demo_login;
  const signIn = async (f: FormData) => {
    const code = step === "code" ? String(f.get("code")) : undefined;
    const answer = await api<Answer>("/login", "POST", { email, password, code });
    if ("two_step_needed" in answer) setStep("code");
    else if ("waiting_for" in answer) { setNote(""); setStep(answer.waiting_for); }
    else onDone(answer);
  };
  const resend = async () => {
    try { await api("/signup/resend", "POST", { email, password }); setNote("A new code is on its way."); } catch (e) { setNote((e as Error).message); }
  };
  const emailField = <Field label="Email" wide><input type="email" autoComplete="username" required maxLength={190} value={email} onChange={(e) => setEmail(e.target.value)} /></Field>;
  const nameField = <Field label="Your name" wide><input autoComplete="name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} /></Field>;
  const newPassword = <PasswordField label="Password" value={password} onChange={setPassword} about={[name, email.split("@")[0]]} />;
  const back = <p><button className="link" onClick={() => { setPassword(""); setStep("password"); }}>Back to sign in</button></p>;
  return (
    <main className="login">
      <div className="login-box">
        <div className="brand"><img src="/icon.svg" alt="" width={32} height={32} /><span>Motorpool</span></div>
        {notice && step === "password" && <p className="notice bad" role="alert">{notice}</p>}
        {step === "password" && <>
          <h1>Sign in to your fleet</h1>
          <Form key="password" submit="Sign in" onSubmit={signIn}>
            {emailField}
            <Field label="Password" wide><input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          </Form>
          <p><button className="link" onClick={() => setStep("forgot")}>Forgot your password?</button></p>
          <p>New here? {config.signup ? <button className="link" onClick={() => { setPassword(""); setStep("signup"); }}>Sign up</button> : <span className="muted">Ask your administrator for an account.</span>}</p>
          {onAndroid() && <p><a className="button" href={siteLink()}>Open in the Motorpool app</a> <a className="button" href="/motorpool.apk" download>Get the app</a></p>}
          {demo && <p className="muted">This is the demo. <button className="link" onClick={() => { setEmail(demo.email); setPassword(demo.password); }}>Fill in the demo account</button></p>}
        </>}
        {step === "code" && <>
          <h1>Enter your code</h1>
          <Form key="code" submit="Continue" onSubmit={signIn}>
            <Field label="Code from your authenticator app" hint="Lost your phone? Enter one of your recovery codes." wide><input name="code" autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false} maxLength={20} required autoFocus /></Field>
          </Form>
          {back}
        </>}
        {step === "signup" && <>
          <h1>Sign up</h1>
          <p className="muted">Use your own email address. We send a code there, and then an administrator decides what you may see.</p>
          <Form key="signup" submit="Sign up" onSubmit={async () => { await api("/signup", "POST", { name, email, password }); setNote(""); setStep("email"); }}>
            {nameField}{emailField}{newPassword}
          </Form>
          {back}
        </>}
        {step === "email" && <>
          <h1>Check your email</h1>
          <p>If {email} can be used for a new account, a 6-digit code is on its way. It works for 15 minutes.</p>
          <Form key="email" submit="Confirm" onSubmit={async (f) => { await api("/signup/confirm", "POST", { email, password, code: f.get("code") }); setStep("approval"); }}>
            <Field label="Code from the email" wide><input name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={7} required autoFocus /></Field>
          </Form>
          <p><button className="link" onClick={resend}>Send a new code</button>{note && <span className="muted" role="status"> {note}</span>}</p>
          {back}
        </>}
        {step === "approval" && <>
          <h1>Waiting for approval</h1>
          <p role="status">Your address is confirmed. An administrator now has to give you access. You will get an email when that is done.</p>
          {back}
        </>}
        {step === "first" && <>
          <h1>Set up Motorpool</h1>
          <p>Make the first administrator. The set-up code is in the server's log. With Docker, this shows it:</p>
          <p><code>docker compose logs api</code></p>
          <Form key="first" submit="Create administrator" onSubmit={async (f) => onDone(await api<User>("/first-admin", "POST", { name, email, password, setup_code: f.get("setup_code") }))}>
            <Field label="Set-up code" wide><input name="setup_code" required maxLength={40} placeholder="XXXX-XXXX-XXXX-XXXX" autoComplete="off" autoCapitalize="characters" spellCheck={false} /></Field>
            {nameField}{emailField}{newPassword}
          </Form>
        </>}
        {step === "forgot" && <>
          <h1>Forgot your password?</h1>
          {config.password_reset ? (
            <Form key="forgot" submit="Email me a link" onSubmit={async () => { await api("/password/forgot", "POST", { email }); setStep("sent"); }}>{emailField}</Form>
          ) : <p>Ask your administrator to set a new password for you, under Settings.</p>}
          {back}
        </>}
        {step === "sent" && <>
          <h1>Check your email</h1>
          <p role="status">If {email} has an account, a link to choose a new password is on its way. It works for 30 minutes.</p>
          {back}
        </>}
      </div>
    </main>
  );
}
