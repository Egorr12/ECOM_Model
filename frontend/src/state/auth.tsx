import { createContext, useContext, useEffect, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useMe } from "../api/queries";
import type { Me, Role } from "../api/types";

const RANK: Record<Role, number> = { viewer: 0, planner: 1, admin: 2 };

interface AuthValue {
  me: Me;
  can: (role: Role) => boolean;
}

const Ctx = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth вне AuthProvider");
  return v;
}

export function AuthGate({ children, login }: { children: ReactNode; login: ReactNode }) {
  const { data, isLoading, isError } = useMe();
  const qc = useQueryClient();
  useEffect(() => {
    const onUnauthorized = () => qc.setQueryData(["me"], null);
    window.addEventListener("ecom:unauthorized", onUnauthorized);
    return () => window.removeEventListener("ecom:unauthorized", onUnauthorized);
  }, [qc]);
  if (isLoading) return null;
  if (isError || !data) return <>{login}</>;
  return <Ctx.Provider value={{ me: data, can: (r) => RANK[data.role] >= RANK[r] }}>{children}</Ctx.Provider>;
}
