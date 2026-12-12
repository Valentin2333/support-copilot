import { Tray } from "@phosphor-icons/react/ssr";
import type { Metadata } from "next";
import { ButtonLink } from "@/components/ui/button";

export const metadata: Metadata = { title: "Page not found" };

/** DESIGN 21.8. Outside the signed-in shell, so it stands on its own. */
export default function NotFound() {
  return (
    <main id="main" className="mx-auto max-w-reading space-y-3 px-4 py-16">
      <h1 className="text-page">This page doesn&apos;t exist.</h1>
      <p className="text-body text-fg-secondary">
        Check the address, or start again from the inbox.
      </p>
      <ButtonLink href="/inbox" icon={<Tray size={16} aria-hidden="true" />}>
        Go to inbox
      </ButtonLink>
    </main>
  );
}
