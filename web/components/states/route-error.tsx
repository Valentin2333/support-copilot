"use client";

import { ArrowClockwise, Tray } from "@phosphor-icons/react/ssr";
import { useEffect, useTransition } from "react";
import { Button, ButtonLink } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";

/**
 * An unexpected rendering error (DESIGN 20.3, 21.8). Reads normally fail softly with
 * LoadError; this is the boundary for everything else. Production hides the message, so
 * none is shown; the digest helps match the server log.
 */
export function RouteError({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  const [pending, startTransition] = useTransition();
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div className="mx-auto w-full max-w-page px-4 py-6 md:px-6 xl:px-8 xl:py-8">
      <Notice
        tone="danger"
        title="Something went wrong while showing this page"
        alert
        action={
          <>
            <Button
              size="sm"
              loading={pending}
              icon={<ArrowClockwise size={16} aria-hidden="true" />}
              onClick={() => startTransition(() => retry())}
            >
              Try again
            </Button>
            <ButtonLink
              href="/inbox"
              size="sm"
              variant="ghost"
              icon={<Tray size={16} aria-hidden="true" />}
            >
              Go to inbox
            </ButtonLink>
          </>
        }
      >
        Your work is not lost. Try again; if it keeps happening, check the dashboard and API logs
        {error.digest ? (
          <>
            {" "}
            (reference <span className="font-mono text-small">{error.digest}</span>)
          </>
        ) : null}
        .
      </Notice>
    </div>
  );
}
