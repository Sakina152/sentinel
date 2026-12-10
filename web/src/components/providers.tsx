"use client";

import { ThemeProvider } from "next-themes";
import { createContext, useCallback, useContext, useMemo, useSyncExternalStore } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { getApi, HAS_BACKEND, type SentinelApi } from "@/lib/api";

const STORAGE_KEY = "sentinel.demoMode";
const EVENT = "sentinel:demo-mode";

function subscribe(cb: () => void) {
  window.addEventListener("storage", cb);
  window.addEventListener(EVENT, cb);
  return () => {
    window.removeEventListener("storage", cb);
    window.removeEventListener(EVENT, cb);
  };
}

function readDemo(): boolean {
  if (!HAS_BACKEND) return true;
  return window.localStorage.getItem(STORAGE_KEY) === "1";
}

interface ModeValue {
  demo: boolean;
  /** false when NEXT_PUBLIC_API_URL is unset: demo mode is then the only mode. */
  canUseLive: boolean;
  setDemo: (demo: boolean) => void;
  api: SentinelApi;
}

const ModeContext = createContext<ModeValue | null>(null);

function ModeProvider({ children }: { children: React.ReactNode }) {
  const demo = useSyncExternalStore(subscribe, readDemo, () => !HAS_BACKEND);
  const setDemo = useCallback((value: boolean) => {
    window.localStorage.setItem(STORAGE_KEY, value ? "1" : "0");
    window.dispatchEvent(new Event(EVENT));
  }, []);
  const value = useMemo<ModeValue>(
    () => ({ demo, canUseLive: HAS_BACKEND, setDemo, api: getApi(demo) }),
    [demo, setDemo],
  );
  return <ModeContext.Provider value={value}>{children}</ModeContext.Provider>;
}

export function useMode(): ModeValue {
  const ctx = useContext(ModeContext);
  if (!ctx) throw new Error("useMode must be used inside <Providers>");
  return ctx;
}

export function useApi(): SentinelApi {
  return useMode().api;
}

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <ModeProvider>
        <TooltipProvider delayDuration={150}>{children}</TooltipProvider>
      </ModeProvider>
    </ThemeProvider>
  );
}
