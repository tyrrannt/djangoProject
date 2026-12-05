"""Настройки редактора CKEditor 5 для портала."""

customColorPalette = [
    {"color": "hsl(4, 90%, 58%)", "label": "Red"},
    {"color": "hsl(340, 82%, 52%)", "label": "Pink"},
    {"color": "hsl(291, 64%, 42%)", "label": "Purple"},
    {"color": "hsl(262, 52%, 47%)", "label": "Deep Purple"},
    {"color": "hsl(231, 48%, 48%)", "label": "Indigo"},
    {"color": "hsl(207, 90%, 54%)", "label": "Blue"},
]

CKEDITOR_5_FILE_STORAGE = "administration_app.utils.CkeditorCustomStorage"

CKEDITOR_5_CONFIGS = {
    "default": {
        "toolbar": [
            "heading",
            "|",
            "bold",
            "italic",
            "link",
            "bulletedList",
            "numberedList",
            "blockQuote",
            "imageUpload",
        ],
    },
    "extends": {
        "language": "ru",
        "blockToolbar": [
            "paragraph",
            "heading1",
            "heading2",
            "heading3",
            "|",
            "bulletedList",
            "numberedList",
            "|",
            "blockQuote",
        ],
        "toolbar": {
            "items": [
                "undo",
                "redo",
                "|",
                "heading",
                "|",
                "fontSize",
                "fontFamily",
                "fontColor",
                "fontBackgroundColor",
                "|",
                "bold",
                "italic",
                "underline",
                "strikethrough",
                "subscript",
                "superscript",
                "code",
                "highlight",
                "removeFormat",
                "|",
                "alignment",
                "outdent",
                "indent",
                "|",
                "bulletedList",
                "numberedList",
                "todoList",
                "|",
                "link",
                "insertImage",
                "imageUpload",
                "insertTable",
                "blockQuote",
                "horizontalLine",
                "mediaEmbed",
                "|",
                "codeBlock",
                "htmlEmbed",
                "sourceEditing",
            ],
            "shouldNotGroupWhenFull": True,
        },
        "fontFamily": {
            "options": [
                "default",
                "Times New Roman, Times, serif",
                "Arial, Helvetica, sans-serif",
                "Calibri, sans-serif",
                "Courier New, Courier, monospace",
                "Georgia, serif",
                "Tahoma, Geneva, sans-serif",
                "Verdana, Geneva, sans-serif",
            ],
            "supportAllValues": True,
        },
        "fontSize": {
            "options": [10, 11, 12, 13, 14, "default", 16, 18, 20, 24, 28, 36],
            "supportAllValues": True,
        },
        "alignment": {
            "options": ["left", "center", "right", "justify"],
        },
        "htmlSupport": {
            "allow": [
                {
                    "name": "/.*/",  # Разрешить все теги
                    "attributes": True,  # Разрешить все атрибуты (классы)
                    "classes": True,  # Разрешить любые названия классов
                    "styles": True,  # Разрешить inline-стили
                }
            ]
        },
        # Важно: если вы хотите вставлять произвольный HTML,
        # добавьте плагин Source Editing
        "extraPlugins": ["GeneralHtmlSupport", "SourceEditing"],
        "list": {
            "properties": {
                "styles": True,
                "startIndex": True,
                "reversed": True,
            }
        },
        "image": {
            "toolbar": [
                "imageTextAlternative",
                "|",
                "imageStyle:alignLeft",
                "imageStyle:alignRight",
                "imageStyle:alignCenter",
                "imageStyle:side",
                "|",
                "resizeImage",
                "linkImage",
            ],
            "styles": [
                "full",
                "side",
                "alignLeft",
                "alignRight",
                "alignCenter",
            ],
        },
        "table": {
            "contentToolbar": [
                "tableColumn",
                "tableRow",
                "mergeTableCells",
                "tableProperties",
                "tableCellProperties",
                "toggleTableCaption",
            ],
            "tableProperties": {
                "borderColors": customColorPalette,
                "backgroundColors": customColorPalette,
            },
            "tableCellProperties": {
                "borderColors": customColorPalette,
                "backgroundColors": customColorPalette,
            },
        },
        "heading": {
            "options": [
                {
                    "model": "paragraph",
                    "title": "Paragraph",
                    "class": "ck-heading_paragraph",
                },
                {
                    "model": "heading1",
                    "view": "h1",
                    "title": "Heading 1",
                    "class": "ck-heading_heading1",
                },
                {
                    "model": "heading2",
                    "view": "h2",
                    "title": "Heading 2",
                    "class": "ck-heading_heading2",
                },
                {
                    "model": "heading3",
                    "view": "h3",
                    "title": "Heading 3",
                    "class": "ck-heading_heading3",
                },
            ]
        },
    },
    "mailbox": {
        "toolbar": [
            "heading",
            "|",
            "fontFamily",
            "fontSize",
            "fontColor",
            "fontBackgroundColor",
            "|",
            "bold",
            "italic",
            "underline",
            "strikethrough",
            "removeFormat",
            "|",
            "alignment",
            "|",
            "bulletedList",
            "numberedList",
            "outdent",
            "indent",
            "|",
            "link",
            "insertTable",
            "blockQuote",
            "horizontalLine",
            "|",
            "sourceEditing",
        ],
        "fontFamily": {
            "options": [
                "default",
                "Times New Roman, Times, serif",
                "Arial, Helvetica, sans-serif",
                "Calibri, sans-serif",
                "Courier New, Courier, monospace",
                "Georgia, serif",
                "Tahoma, Geneva, sans-serif",
                "Verdana, Geneva, sans-serif",
            ],
            "supportAllValues": True,
        },
        "fontSize": {
            "options": [10, 11, 12, 13, 14, "default", 16, 18, 20, 24, 28, 36],
            "supportAllValues": True,
        },
        "alignment": {
            "options": ["left", "center", "right", "justify"],
        },
        "table": {
            "contentToolbar": [
                "tableColumn",
                "tableRow",
                "mergeTableCells",
                "tableProperties",
                "tableCellProperties",
            ],
            "tableProperties": {
                "borderColors": customColorPalette,
                "backgroundColors": customColorPalette,
            },
            "tableCellProperties": {
                "borderColors": customColorPalette,
                "backgroundColors": customColorPalette,
            },
        },
        "heading": {
            "options": [
                {
                    "model": "paragraph",
                    "title": "Обычный текст",
                    "class": "ck-heading_paragraph",
                },
                {
                    "model": "heading1",
                    "view": "h1",
                    "title": "Заголовок 1",
                    "class": "ck-heading_heading1",
                },
                {
                    "model": "heading2",
                    "view": "h2",
                    "title": "Заголовок 2",
                    "class": "ck-heading_heading2",
                },
                {
                    "model": "heading3",
                    "view": "h3",
                    "title": "Заголовок 3",
                    "class": "ck-heading_heading3",
                },
            ]
        },
        "image": {
            "toolbar": [
                "imageTextAlternative",
                "|",
                "imageStyle:alignLeft",
                "imageStyle:alignRight",
                "imageStyle:alignCenter",
                "imageStyle:side",
                "|",
            ],
            "styles": [
                "full",
                "side",
                "alignLeft",
                "alignRight",
                "alignCenter",
            ],
        },
        "htmlSupport": {
            "allow": [
                {
                    "name": "/.*/",
                    "attributes": True,
                    "classes": True,
                    "styles": True,
                }
            ]
        },
        "extraPlugins": ["GeneralHtmlSupport", "SourceEditing"],
    },
}
