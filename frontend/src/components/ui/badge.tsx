"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-medium ring-1 ring-inset transition-colors",
  {
    variants: {
      variant: {
        success: "bg-success/12 text-success ring-success/25",
        warning: "bg-warning/12 text-warning ring-warning/25",
        danger: "bg-destructive/12 text-destructive ring-destructive/25",
        info: "bg-[var(--chart-4)]/12 text-[var(--chart-4)] ring-[var(--chart-4)]/25",
        neutral: "bg-muted text-muted-foreground ring-border",
        default: "bg-primary/12 text-primary ring-primary/25",
        outline: "bg-transparent text-foreground ring-border",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  }
);

interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { badgeVariants };
