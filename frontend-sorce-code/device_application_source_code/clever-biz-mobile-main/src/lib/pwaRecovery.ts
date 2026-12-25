const STALE_CHUNK_ERROR =
  /dynamically imported module|module script|ChunkLoadError|Loading chunk|Importing a module script failed/i;

declare global {
  interface Window {
    __forceFreshAppReload?: (force?: boolean) => Promise<boolean>;
    __markAppReady?: () => void;
  }
}

export function isStaleChunkError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error);
  return STALE_CHUNK_ERROR.test(message);
}

export async function recoverFromStaleChunk(error: unknown): Promise<boolean> {
  if (!isStaleChunkError(error)) return false;

  try {
    return (await window.__forceFreshAppReload?.(false)) === true;
  } catch {
    return false;
  }
}

export function markAppReady(): void {
  window.__markAppReady?.();
}
