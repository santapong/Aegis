"use client";

import { forwardRef, useId } from "react";
import { cn } from "@/lib/utils";

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  helperText?: string;
  icon?: React.ReactNode;
}

const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ className, label, error, helperText, icon, id, type, ...props }, ref) => {
    const generatedId = useId();
    const inputId = id || generatedId;

    const inputElement = (
      <input
        ref={ref}
        id={inputId}
        type={type}
        className={cn(
          "flex h-9 w-full rounded-xl border bg-muted/50 px-3.5 py-2 text-sm text-foreground transition-colors",
          "file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground",
          "placeholder:text-muted-foreground",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:border-transparent",
          "disabled:cursor-not-allowed disabled:opacity-50",
          icon && "pl-10",
          error ? "border-destructive" : "border-input hover:border-muted-foreground/40",
          className
        )}
        {...props}
      />
    );

    return (
      <div className="space-y-1.5">
        {label && (
          <label htmlFor={inputId} className="block text-sm font-medium text-foreground">
            {label}
          </label>
        )}
        {icon ? (
          <div className="relative flex items-center">
            <span className="pointer-events-none absolute left-3.5 flex items-center text-muted-foreground">
              {icon}
            </span>
            {inputElement}
          </div>
        ) : (
          inputElement
        )}
        {error && <p className="text-xs text-destructive">{error}</p>}
        {helperText && !error && (
          <p className="text-xs text-muted-foreground">{helperText}</p>
        )}
      </div>
    );
  }
);

Input.displayName = "Input";

export { Input };
