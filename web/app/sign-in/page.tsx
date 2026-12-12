import type { Metadata } from "next";
import { Notice } from "@/components/ui/notice";

import { safeNextPath } from "@/lib/display-name";
import { readDashboardConfig } from "@/lib/server/data";
import { signInDemoPassword } from "@/lib/server/demo-access";
import { apiBaseUrl, dashboardPassword, sessionSecret, webDemoFlag } from "@/lib/server/env";
import { SignInForm } from "./sign-in-form";

export const metadata: Metadata = { title: "Sign in" };

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

async function apiReachable(): Promise<boolean> {
  try {
    const response = await fetch(`${apiBaseUrl()}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2_000),
    });
    return response.ok;
  } catch {
    return false;
  }
}

/** Sign-in (DESIGN 21.1): one team password plus the person's display name. */
export default async function SignInPage({ searchParams }: Props) {
  const params = await searchParams;
  const reason = typeof params.reason === "string" ? params.reason : null;
  const next = safeNextPath(typeof params.next === "string" ? params.next : null);
  const configured = Boolean(dashboardPassword() && sessionSecret());
  const webDemo = webDemoFlag();
  // The API's config is read only on demo deployments: it must confirm demo mode before the
  // password is shown (D-49); unreadable means no password (fail closed).
  const [reachable, config] = await Promise.all([
    apiReachable(),
    webDemo ? readDashboardConfig() : Promise.resolve(null),
  ]);
  const demoPassword = signInDemoPassword(webDemo, config, dashboardPassword());

  return (
    <main
      id="main"
      className="flex min-h-dvh flex-col items-center px-4 pt-16 pb-10 tall:justify-center tall:pt-10"
    >
      <div className="w-full max-w-auth space-y-6">
        <div className="space-y-1">
          <p className="font-semibold text-fg text-heading">Support Copilot</p>
          <p className="text-small text-fg-secondary">
            Review the AI&rsquo;s replies to your store&rsquo;s customer emails.
          </p>
        </div>
        {reason === "expired" ? (
          <Notice tone="attention" headingLevel={null}>
            Your session ended. Sign in again to continue.
          </Notice>
        ) : null}
        {reason === "signed-out" ? (
          <Notice tone="info" headingLevel={null}>
            You signed out.
          </Notice>
        ) : null}
        {!reachable ? (
          <Notice tone="danger" headingLevel={null}>
            Can&rsquo;t reach the Support Copilot API. Check that the API is running. You can still
            sign in.
          </Notice>
        ) : null}
        <div className="space-y-5 rounded-lg border border-line bg-surface p-6">
          <h1 className="text-title">Sign in</h1>
          {!configured ? (
            <Notice tone="danger" headingLevel={null}>
              Sign-in is not set up. Set DASHBOARD_PASSWORD (12 characters or more) and
              SESSION_SECRET (32 characters or more) for the dashboard, then restart it.
            </Notice>
          ) : null}
          {demoPassword ? <DemoAccess password={demoPassword} /> : null}
          <SignInForm next={next} />
        </div>
      </div>
    </main>
  );
}

function DemoAccess({ password }: { password: string }) {
  return (
    <Notice tone="info" headingLevel={null}>
      Demo access: use any name and the password{" "}
      <span className="font-mono text-fg">{password}</span>.
    </Notice>
  );
}
