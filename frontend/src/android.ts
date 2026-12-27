/** The Android app shows these same pages and adds its name to the browser's. */
export const inApp = () => navigator.userAgent.includes("MotorpoolAndroid/");
export const onAndroid = () => navigator.userAgent.includes("Android") && !inApp();

/** Opens the fleet website in the app, so nobody has to type its address. */
export const siteLink = () => `intent://site?${new URLSearchParams({ server: location.origin })}#Intent;scheme=motorpool;package=app.motorpool.fleet;S.browser_fallback_url=${encodeURIComponent(`${location.origin}/motorpool.apk`)};end`;

/** Opens the app on this vehicle. If it is not installed, the phone comes back to the same page. */
export function appLink(id: string, key: string) {
  const query = new URLSearchParams({ server: location.origin, id, key });
  return `intent://trip?${query}#Intent;scheme=motorpool;package=app.motorpool.fleet;S.browser_fallback_url=${encodeURIComponent(`${location.origin}/track#${id}.${key}`)};end`;
}
