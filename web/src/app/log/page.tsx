import type { Metadata } from "next";
import { LogPage } from "@/components/log/log-page";

export const metadata: Metadata = { title: "Audit log" };

export default function Page() {
  return <LogPage />;
}
