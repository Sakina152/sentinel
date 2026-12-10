"use client";

import { Suspense } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Monitor, Moon, ShieldCheck, Sun } from "lucide-react";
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
  { href: "/review", label: "Review" },
  { href: "/log", label: "Audit log" },
  { href: "/metrics", label: "Metrics" },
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

export function SiteHeader() {
  const { demo } = useMode();
  return (
    <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur supports-[backdrop-filter]:bg-background/75">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5">
        <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight" aria-label="Sentinel home">
          <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <ShieldCheck className="size-4" aria-hidden />
          </span>
          Sentinel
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
