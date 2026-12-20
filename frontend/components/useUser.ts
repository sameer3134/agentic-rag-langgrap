"use client";

import { useCallback, useEffect, useState } from "react";
import { USER_STORAGE_KEY } from "@/lib/config";

/**
 * The current workspace name, persisted in localStorage.
 * `undefined` while loading (avoids a flash of the name form on refresh),
 * `null` when none is set.
 */
export function useUser() {
  const [user, setUserState] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    setUserState(window.localStorage.getItem(USER_STORAGE_KEY));
  }, []);

  const setUser = useCallback((name: string) => {
    window.localStorage.setItem(USER_STORAGE_KEY, name);
    setUserState(name);
  }, []);

  const clearUser = useCallback(() => {
    window.localStorage.removeItem(USER_STORAGE_KEY);
    setUserState(null);
  }, []);

  return { user, setUser, clearUser };
}
