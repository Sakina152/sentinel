"use client";

import { Suspense } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Monitor, Moon, Sun } from "lucide-react";
import { cn } from "@/lib/utils";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useMode } from "./providers";

const NAV = [
  { href: "/", label: "Ask" },
  { href: "/review", label: "Review queue" },
  { href: "/log", label: "Audit log" },
  { href: "/metrics", label: "Results" },
  { href: "/kb", label: "Knowledge base" },
  { href: "/about", label: "How it works" },
];

function ThemeMenu() {
  const { theme, setTheme } = useTheme();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Colour theme">
          <Sun className="size-4 dark:hidden" aria-hidden />
          <Moon className="hidden size-4 dark:block" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuRadioGroup value={theme ?? "system"} onValueChange={setTheme}>
          <DropdownMenuRadioItem value="light"><Sun aria-hidden /> Light</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark"><Moon aria-hidden /> Dark</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system"><Monitor aria-hidden /> System</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function ModeSwitch() {
  const { demo, setDemo, canUseLive } = useMode();
  return (
    <div className="flex items-center gap-2">
      <Switch
        id="demo-mode"
        checked={demo}
        onCheckedChange={setDemo}
        disabled={!canUseLive}
        aria-describedby="demo-mode-hint"
      />
      <Label htmlFor="demo-mode" className="text-xs whitespace-nowrap">
        Demo mode
      </Label>
      <span id="demo-mode-hint" className="sr-only">
        {canUseLive
          ? "When on, the app uses recorded sample data instead of the live backend."
          : "No backend URL is configured, so the app always uses recorded sample data."}
      </span>
    </div>
  );
}

/** The nav links; `pathname` null means "not known yet" (prerendered shell): no link is marked active. */
function NavLinks({ pathname }: { pathname: string | null }) {
  return (
      <nav aria-label="Main" className="order-3 -mx-1 flex w-full gap-1 overflow-x-auto md:order-none md:w-auto">
        {NAV.map((item) => {
          const active = pathname !== null && (item.href === "/" ? pathname === "/" : pathname.startsWith(item.href));
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "rounded-md px-2.5 py-1.5 text-sm whitespace-nowrap text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                active && "bg-muted font-medium text-foreground",
              )}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>
  );
}

/** Reads the URL, so it sits inside Suspense (dynamic routes like /log/[id] can't know it at build time). */
function ActiveNav() {
  return <NavLinks pathname={usePathname()} />;
}

/** Logo: a shield holding two overlapping answer bubbles (two AIs) and the audit check. */
function SentinelMark() {
  return (
    <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden>
      <defs>
        <linearGradient id="sentinel-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4f46e5" />
          <stop offset="1" stopColor="#0d9488" />
        </linearGradient>
      </defs>
      <path d="M16 2 4 6.5v8.2c0 7.4 5.1 13.2 12 15.3 6.9-2.1 12-7.9 12-15.3V6.5L16 2Z" fill="url(#sentinel-g)" />
      <rect x="8.5" y="9" width="10" height="7" rx="2" fill="#fff" fillOpacity=".35" />
      <rect x="13.5" y="12" width="10" height="7" rx="2" fill="#fff" fillOpacity=".55" />
      <path d="m11.5 21 3 3 6-6" fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function SiteHeader() {
  const { demo } = useMode();
  return (
    <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur supports-[backdrop-filter]:bg-background/75">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5">
        <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight" aria-label="Sentinel home">
          <SentinelMark />
          <span className="leading-none">
            Sentinel
            <span className="mt-0.5 hidden text-[0.65rem] font-normal tracking-wide text-muted-foreground sm:block">
              AI compliance auditor
            </span>
          </span>
        </Link>
        <Suspense fallback={<NavLinks pathname={null} />}>
          <ActiveNav />
        </Suspense>
        <div className="ml-auto flex items-center gap-3">
          <span
            className="rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-xs font-medium whitespace-nowrap text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
            title="Lumora Bank is a fictional institution. All products, rates and records are demo data."
          >
            Demo · fictional bank<span className="hidden sm:inline">{demo ? " · sample data" : ""}</span>
          </span>
          <ModeSwitch />
          <ThemeMenu />
        </div>
      </div>
    </header>
  );
}
