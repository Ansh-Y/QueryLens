import Editor from "@monaco-editor/react";
import type * as monacoNs from "monaco-editor";
import { useEffect, useRef } from "react";
import { fetchSqlAutocomplete } from "../../services/queriesApi";
import { useUIStore } from "../../stores/uiStore";

interface SqlMonacoEditorProps {
  value: string;
  onChange: (nextValue: string) => void;
  onRunShortcut?: () => void;
  connectionId?: string | null;
}

const FALLBACK_SQL_KEYWORDS = [
  "SELECT",
  "FROM",
  "WHERE",
  "JOIN",
  "LEFT JOIN",
  "GROUP BY",
  "ORDER BY",
  "HAVING",
  "LIMIT",
  "OFFSET",
  "WITH",
  "EXPLAIN",
];

export function SqlMonacoEditor({
  value,
  onChange,
  onRunShortcut,
  connectionId,
}: SqlMonacoEditorProps) {
  const theme = useUIStore((state) => state.theme);
  const completionDisposableRef = useRef<{ dispose: () => void } | null>(null);
  const connectionIdRef = useRef<string | null | undefined>(connectionId);

  useEffect(() => {
    connectionIdRef.current = connectionId;
  }, [connectionId]);

  useEffect(() => {
    return () => {
      completionDisposableRef.current?.dispose();
      completionDisposableRef.current = null;
    };
  }, []);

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

          completionDisposableRef.current?.dispose();
          completionDisposableRef.current = monaco.languages.registerCompletionItemProvider(
            "sql",
            {
              triggerCharacters: [".", " "],
              provideCompletionItems: async (
                model: monacoNs.editor.ITextModel,
                position: monacoNs.Position,
              ) => {
                const word = model.getWordUntilPosition(position);
                const range = {
                  startLineNumber: position.lineNumber,
                  endLineNumber: position.lineNumber,
                  startColumn: word.startColumn,
                  endColumn: word.endColumn,
                };
                const prefix = word.word ?? "";

                try {
                  const res = await fetchSqlAutocomplete(prefix, connectionIdRef.current);
                  return {
                    suggestions: res.suggestions.map((item) => {
                      let kind = monaco.languages.CompletionItemKind.Keyword;
                      if (item.kind === "table") {
                        kind = monaco.languages.CompletionItemKind.Struct;
                      } else if (item.kind === "column") {
                        kind = monaco.languages.CompletionItemKind.Field;
                      } else if (item.kind === "function") {
                        kind = monaco.languages.CompletionItemKind.Function;
                      }
                      return {
                        label: item.token,
                        kind,
                        insertText: item.token,
                        detail: item.detail ?? item.kind,
                        range,
                      };
                    }),
                  };
                } catch {
                  const lowerPrefix = prefix.toLowerCase();
                  return {
                    suggestions: FALLBACK_SQL_KEYWORDS.filter(
                      (kw) => !lowerPrefix || kw.toLowerCase().startsWith(lowerPrefix),
                    ).map((kw) => ({
                      label: kw,
                      kind: monaco.languages.CompletionItemKind.Keyword,
                      insertText: kw,
                      range,
                    })),
                  };
                }
              },
            },
          );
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
