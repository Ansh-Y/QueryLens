import Editor from "@monaco-editor/react";
import { useUIStore } from "../../stores/uiStore";

interface SqlMonacoEditorProps {
  value: string;
  onChange: (nextValue: string) => void;
  onRunShortcut?: () => void;
}

export function SqlMonacoEditor({ value, onChange, onRunShortcut }: SqlMonacoEditorProps) {
  const theme = useUIStore((state) => state.theme);

  return (
    <div className="overflow-hidden rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)]">
      <Editor
        height="260px"
        defaultLanguage="sql"
        value={value}
        theme={theme === "dark" ? "vs-dark" : "light"}
        onChange={(next) => onChange(next ?? "")}
        onMount={(editor, monaco) => {
          if (onRunShortcut) {
            editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => {
              onRunShortcut();
            });
          }
        }}
        options={{
          minimap: { enabled: false },
          fontSize: 13,
          lineNumbers: "on",
          scrollBeyondLastLine: false,
          automaticLayout: true,
          wordWrap: "on",
          tabSize: 2,
          padding: { top: 12, bottom: 12 },
        }}
        loading={
          <div className="flex h-[260px] items-center justify-center font-mono text-xs text-[var(--ql-text-muted)]">
            Loading SQL editor...
          </div>
        }
      />
    </div>
  );
}
