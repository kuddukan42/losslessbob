/// <reference types="vite/client" />

/** App version string injected at build time from gui_next/package.json. */
declare const __APP_VERSION__: string

interface Window {
  api: {
    flaskPort:       number
    flaskBase:       string
    platform:        NodeJS.Platform
    backendReady:    () => Promise<boolean>
    apiToken:        () => Promise<string>
    setWindowBg:     (color: string) => void
    pickFolders:     () => Promise<string[]>
    pickDir:         () => Promise<string | null>
    pathForFile:     (file: File) => string
    pickFile:        (opts?: { title?: string; filters?: { name: string; extensions: string[] }[] }) => Promise<string | null>
    openPath:        (path: string) => Promise<string>
    writeClipboard:  (text: string) => Promise<boolean>
    saveFile:        (content: string, filename: string) => Promise<boolean>
    printDossierPdf: (url: string, filename: string) => Promise<boolean>
    pickAndReadFile:  (opts?: { title?: string; filters?: { name: string; extensions: string[] }[] }) => Promise<string | null>
    pickAndReadFiles: (opts?: { title?: string; filters?: { name: string; extensions: string[] }[] }) => Promise<{ path: string; content: string }[]>
    consumePipelineFolders: () => Promise<string[]>
    onPipelineFolders: (cb: (paths: string[]) => void) => () => void
  }
}
