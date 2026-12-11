"use client";

import dynamic from "next/dynamic";

// The page runs only in the browser: it keeps the chat's id in localStorage, which the build
// (static export, no server) cannot read.
const App = dynamic(() => import("@/components/App"), { ssr: false });

export default function Page() {
  return <App />;
}
