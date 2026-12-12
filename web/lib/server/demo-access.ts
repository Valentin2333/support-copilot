import { demoPasswordToShow } from "@/lib/demo-copy";
import type { DashboardConfig } from "@/lib/schemas";

/**
 * The sign-in page's demo password (DESIGN 21.1, D-50). When the dashboard runs with
 * DEMO_MODE=true but the password is withheld, the operator learns why from one server log
 * warning per process (the cause only, never the password); visitors are told nothing.
 * Server-side only: imported by the sign-in page.
 */
let warned = false;

export function signInDemoPassword(
  webDemo: boolean,
  config: Pick<DashboardConfig, "demo_mode"> | null,
  password: string | null,
  warn: (message: string) => void = console.warn,
): string | null {
  const shown = demoPasswordToShow(webDemo, config, password);
  if (!webDemo || shown !== null || warned) return shown;
  const cause =
    config === null
      ? "dashboard config unreadable"
      : config.demo_mode !== true
        ? "API demo_mode is false"
        : null;
  if (cause) {
    warned = true;
    warn(`DEMO_MODE is true but the sign-in page shows no demo password: ${cause}.`);
  }
  return shown;
}
