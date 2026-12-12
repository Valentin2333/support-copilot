"use client";

import { ArrowClockwise } from "@phosphor-icons/react/ssr";
import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import { type LoadErrorKind, loadErrorCopy } from "@/lib/error-copy";

/** A failed read, with "Try again" that re-runs the Server Component (DESIGN 20.3). */
export function LoadError({ kind, className }: { kind: LoadErrorKind; className?: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const copy = loadErrorCopy(kind);
  return (
    <Notice
      tone="danger"
      title={copy.title}
      className={className}
      action={
        <Button
          size="sm"
          loading={pending}
          icon={<ArrowClockwise size={16} aria-hidden="true" />}
          onClick={() => startTransition(() => router.refresh())}
        >
          Try again
        </Button>
      }
    >
      {copy.body}
    </Notice>
  );
}
