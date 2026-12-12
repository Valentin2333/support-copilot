import {
  CheckCircle,
  CircleDashed,
  CircleNotch,
  Clock,
  CurrencyCircleDollar,
  HandPalm,
  Info,
  ListChecks,
  PaperPlaneTilt,
  SealCheck,
  ShieldWarning,
  Warning,
  WarningCircle,
  WarningOctagon,
  XCircle,
} from "@phosphor-icons/react/ssr";
import type { StateIconName } from "@/lib/labels";

const ICONS = {
  CheckCircle,
  CircleDashed,
  CircleNotch,
  Clock,
  CurrencyCircleDollar,
  HandPalm,
  Info,
  ListChecks,
  PaperPlaneTilt,
  SealCheck,
  ShieldWarning,
  Warning,
  WarningCircle,
  WarningOctagon,
  XCircle,
} as const;

/** A state icon by name (labels.ts). Decorative: the text beside it carries the meaning. */
export function StateIcon({
  name,
  size = 16,
  className,
}: {
  name: StateIconName;
  size?: 14 | 16 | 20;
  className?: string;
}) {
  const Icon = ICONS[name];
  return <Icon size={size} aria-hidden="true" className={className} />;
}
