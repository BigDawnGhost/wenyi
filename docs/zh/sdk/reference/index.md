# 参考

这几页上的名称都来自同一个导入：

```python
import wenyi_core as wy
```

各页写明每样东西怎么调用：

- 带值的参数可以省略，例如 `context=None`，写出来的就是省略时的取值。
  传入这类参数时请写上参数名。
- `original=...` 必须提供，而且要写参数名。
- 注释 `# -> list[RichText]` 说明返回什么。

参数类型在源文件里，编辑器的提示也会显示。

| 页面 | 名称 |
|---|---|
| [引擎](engine.md) | `Engine`、`Issue`、`Prompt`、`Readings`、`parallel` |
| [模型](models.md) | `Model`、`Reply` |
| [项目](project.md) | `Project`、`Batch` |
| [文本与单元](text.md) | `Unit`、`RichText`、`TextRun`、`RichTextBuilder`、`Span`、`Placeholder`、`protect`、`split_text`、`sample_text`、`join_text`、`chapter_texts`、`OBJECT_CHAR` |
| [术语](glossary.md) | `Glossary`、`Term` |
| [读写文件](documents.md) | `read`、`write`、`PdfBridge`、`book_title` |
| [编辑与版本](editing.md) | `Editor`、`Edits`、`Match`、`TextChange`、`Epub`、`TocEntry`、`BookWorkspace` |
| [内置流程](workflow.md) | `BookWorkflow`、`BookExport`、`BookResult` |
| [错误](errors.md) | `WenyiError`、`ProviderRequestError`、`TranslationError`、`ReviewOutputError`、`PrecisionError`、`TitleOutputError` |
| [步骤](steps.md) | `ModelStep`、`Translator`、`PrecisionTranslator`、`Aligner`、`Polisher`、`Reviewer`、`EvidenceReviewer`、`Reviser`、`TermExtractor`、`TermNotes`、`Analyst`、`detect_language`、`Draft`、`PrecisionInputs`、`ProvisionalPatch`、`ReviewFixerProtocolError`、`NoteWindow`、`TranslatedSegmentEvidence` |
