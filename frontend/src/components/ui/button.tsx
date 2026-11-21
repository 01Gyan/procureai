import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

/**
 * Editorial-industrial button. Flat, 2px radius, no shadows.
 *
 * Copper fill (`default`) is reserved for genuinely primary human actions —
 * "Confirm match", "Approve supplier", "Save decision". Everything else uses
 * `secondary`, `outline` or `ghost`, so copper never becomes background noise.
 */
const buttonVariants = cva(
  [
    "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[2px]",
    "font-sans font-medium tracking-tight transition-colors",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
    "focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--surface-paper)]",
    "disabled:pointer-events-none disabled:opacity-50",
  ].join(" "),
  {
    variants: {
      variant: {
        default:
          "bg-[var(--accent)] text-[var(--accent-contrast)] hover:brightness-110",
        secondary:
          "bg-[var(--surface-sunk)] text-[var(--ink-900)] hover:bg-[var(--rule)]",
        outline:
          "border border-[var(--rule)] bg-transparent text-[var(--ink-900)] hover:bg-[var(--surface-sunk)]",
        ghost:
          "bg-transparent text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]",
        destructive:
          "bg-[var(--flag-risk)] text-[var(--accent-contrast)] hover:brightness-110",
        link:
          "bg-transparent px-0 text-[var(--accent)] underline decoration-1 underline-offset-4 hover:decoration-2",
      },
      size: {
        default: "h-9 px-4 text-[13px]",
        sm: "h-8 px-3 text-[12px]",
        lg: "h-10 px-6 text-sm",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp
        ref={ref}
        className={cn(buttonVariants({ variant, size }), className)}
        {...props}
      />
    );
  },
);
Button.displayName = "Button";

export { buttonVariants };
