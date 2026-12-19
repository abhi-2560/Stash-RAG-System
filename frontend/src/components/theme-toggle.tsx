"use client";

import { Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";

type Theme = "light" | "dark";

const THEME_EVENT = "theme-change";

function subscribe(callback: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key === "theme") {
      document.documentElement.classList.toggle("dark", event.newValue !== "light");
      callback();
    }
  };
  window.addEventListener(THEME_EVENT, callback);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(THEME_EVENT, callback);
    window.removeEventListener("storage", onStorage);
  };
}

function getSnapshot(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

function getServerSnapshot(): Theme | null {
  return null;
}

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  function toggle() {
    const next: Theme = theme === "dark" ? "light" : "dark";
    document.documentElement.classList.toggle("dark", next === "dark");
    try {
      localStorage.setItem("theme", next);
    } catch {
      // Ignore storage failures in restricted contexts.
    }
    window.dispatchEvent(new Event(THEME_EVENT));
  }

  const isDark = theme === "dark";
  const label = isDark ? "Light" : "Dark";

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={toggle}
      aria-label={theme ? `Switch to ${label.toLowerCase()} theme` : "Switch theme"}
      title={theme ? `Switch to ${label.toLowerCase()} theme` : "Switch theme"}
      className="px-2 sm:px-3"
    >
      {theme === null ? (
        <span aria-hidden className="size-3.5" />
      ) : isDark ? (
        <Sun aria-hidden />
      ) : (
        <Moon aria-hidden />
      )}
      <span className="hidden sm:inline">{theme ? label : "Theme"}</span>
    </Button>
  );
}
