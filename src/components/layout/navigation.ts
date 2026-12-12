import { FolderKanban } from "lucide-react";

export const entries = [{ id: "explorer", title: "资源管理器", icon: FolderKanban }] as const;
export type Workspace = typeof entries[number]["id"];
