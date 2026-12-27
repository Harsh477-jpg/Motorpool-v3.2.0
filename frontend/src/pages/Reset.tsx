import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Field, Form, PasswordField } from "../ui";

/** Opened from the link in a password email. The token follows the # so that it never reaches a server log. */
export default function Reset({ onDone }: { onDone: () => void }) {
  const [token] = useState(() => location.hash.slice(1));
  const [done, setDone] = useState(false);
  const save = async (f: FormData) => {
    if (f.get("new") !== f.get("again")) throw new Error("The two passwords are not the same");
    await api("/password/reset", "POST", { token, new: f.get("new") });
    history.replaceState(null, "", "/reset");
    setDone(true);
  };
  return (
    <main className="login">
      <div className="login-box">
        <div className="brand"><img src="/icon.svg" alt="" width={32} height={32} /><span>Motorpool</span></div>
        <h1>Choose a new password</h1>
        {done ? <p className="notice ok" role="status">Your password has been changed.</p> : !token ? <p className="notice bad" role="alert">This link is not complete. Open it again from the email.</p> : (
          <Form submit="Save password" onSubmit={save}>
            <PasswordField label="New password" name="new" />
            <Field label="New password again" wide><input name="again" type="password" autoComplete="new-password" required maxLength={200} /></Field>
          </Form>
        )}
        <p><Link to="/" onClick={() => done && onDone()}>Go to sign in</Link></p>
      </div>
    </main>
  );
}
