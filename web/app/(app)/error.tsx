"use client";

import { RouteError } from "@/components/states/route-error";

export default function AppError(props: { error: Error & { digest?: string }; retry: () => void }) {
  return <RouteError {...props} />;
}
