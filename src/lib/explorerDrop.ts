type Imported = { file: File; path: string };

async function readEntry(entry: FileSystemEntry, prefix: string): Promise<Imported[]> {
  const path = prefix + entry.name;
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject));
    return [{ file, path }];
  }
  if (!entry.isDirectory) return [];
  const result: Imported[] = [];
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  for (;;) {
    const entries = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
    if (!entries.length) return result;
    for (const child of entries) result.push(...await readEntry(child, path + "/"));
  }
}

export function droppedFiles(transfer: DataTransfer) {
  const fallback = [...transfer.files].map(file => ({ file, path: file.webkitRelativePath || file.name }));
  const entries = [...transfer.items].filter(item => item.kind === "file").map(item => item.webkitGetAsEntry?.());
  return entries.some(Boolean)
    ? Promise.all(entries.map((entry, i) => entry ? readEntry(entry, "") : fallback[i] ? [fallback[i]] : [])).then(results => results.flat())
    : Promise.resolve(fallback);
}

export function dragBadge(transfer: DataTransfer, label: string) {
  const badge = document.createElement("span");
  badge.className = "organizer-drag-badge";
  badge.textContent = label;
  document.body.append(badge);
  transfer.setDragImage(badge, 10, 10);
  requestAnimationFrame(() => badge.remove());
}
