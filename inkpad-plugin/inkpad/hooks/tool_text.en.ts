export default {
  "ink_connect": {
    "@host": {
      "codex,agy": {
        "description": {
          "@host": {
            "codex": "Call this when the user types /ink or ink, or says \"connect ThinkPaper\", \"link ThinkPaper\" or \"check ThinkPaper\". Fill in about when connecting. Connects this session and reports the tablet's status and how many pages are waiting. Does not wait for pages; returns at once. The result tells you what to do next.",
            "agy": "Call this when the user types /ink or says \"connect ThinkPaper\" or \"check ThinkPaper\". Connects this session and reports the tablet's current status. Fill in about when connecting. action can be: connect (connect and keep the connection alive; the default), here (send the notebook open on the tablet to this session instead), off (disconnect and remove this session from the tablet's list), status (only check the status), stop (stop the server). Returns at once and does not block waiting."
          }
        },
        "inputSchema": {
          "type": "object",
          "properties": {
            "action": {
              "@host": {
                "agy": {
                  "type": "string",
                  "enum": [
                    "connect",
                    "here",
                    "off",
                    "status",
                    "stop"
                  ],
                  "description": "The action to take. Default: connect"
                }
              }
            },
            "language": {
              "@host": {
                "codex": {
                  "type": "string",
                  "enum": ["en", "zh"],
                  "description": "Which language ThinkPaper uses for what it sends you (connection status, wake messages, tool results, submitted pages): en for English, zh for Chinese. Set it only when the user asks for a language or is using one. A language set in this session comes first. If you leave it out, the language this session last set stays. If this session never set one, ThinkPaper's own setting decides: ai_language in config.json, then the language chosen on the tablet, then Chinese."
                }
              }
            },
            "about": {
              "type": "string",
              "description": "One sentence on what this session is doing, at most 20 characters, for example 'Ch. 3 proof cleanup'. Shown in the session list on the user's tablet, to help the user recognize this session. Do not include the user's private information, keys or paths."
            }
          }
        }
      }
    }
  },
  "ink_wait": {
    "@host": {
      "codex": {
        "description": "Waits for the next page the user sends from ThinkPaper on the tablet by tapping AI (it may also be another ThinkPaper message: a late answer to a question card or confirmation card, or a notice that an edit was withdrawn). Call it when the user says \"wait for what I write on ThinkPaper\", when a new [ThinkPaper] message asks you to fetch, or when ink_connect says pages are waiting. Follow the fixed rules when reading the message you get, and write back with ink_reply. The page image and stroke sheet (with the card image, if there is a card) are attached to the result; the first time, ThinkPaper's fixed rules are also included at the top. When no submission is waiting, the result says you are connected and can end this turn, or asks you to call again and keep waiting. If the user said something in the session, respond to the user first.",
        "inputSchema": {
          "type": "object",
          "properties": {
            "timeout": {
              "type": "number",
              "description": "How many seconds to wait at most. Default 45, maximum 290 (for the Antigravity client, both the default and the maximum are 170). Usually leave it out"
            }
          }
        }
      }
    }
  },
  "ink_reply": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Writes your answer back onto ThinkPaper on the user's tablet, where it appears in blue handwriting. ThinkPaper decides where to put it; you only need to point anchor at the right place. write: a long answer (can have several paragraphs, with \\n for line breaks; a line on its own written as $$…$$ is typeset as a formula), used instead of answering in the session: set anchor to the red-pen writing you are answering (or the ink it refers to), and q to the question's original text. In a blank notebook, if the answer is not too long (about 10 lines or fewer) and there is room nearby, ThinkPaper places it on the page beside what it answers (joined by a thin line; if the user's later writing covers it, it folds back into a numbered badge); otherwise the tablet adds a numbered badge there, and the user taps the badge to see the full text, which takes no room on the page. To say where you want it, use place (right/below/left/above, or a pixel box in the message image); ThinkPaper tries there first and, if it does not fit, searches as usual. To keep it folded, use fold: true. On document pages and pushed pages it is always a numbered badge. note/question: a short note (about 80 characters or fewer; if it is longer, ThinkPaper folds it into a numbered-badge card, and the tool result says so), joined by a thin line to the ink it points to: in a blank notebook, ThinkPaper finds empty space nearby for it, and if the user's later writing covers it, it folds into a small blue dot (tap to show it); on document pages and pushed pages, notes are lined up in a column on the right. underline/circle/arrow: marks drawn on the ink. read: your reading (transcription) of a group of handwriting (transcribe exactly as written; do not translate or explain), with anchor set to the group number. Every time you reply, send one read for each red-pen group, each group you respond to this time, and each group listed in the message under \"Groups without a reading yet\" (when the user turns on \"What AI read\", readings show in small grey text under those strokes; the tool result names any groups you missed). anchor/from/to use the group numbers in the message image (g1, g2, …); to point at printed text or a place with no number, use box (pixel coordinates [x0,y0,x1,y1] in that page's image in the message; page coordinates when no submission is given). To reply to a submission, include its submission. Without submission, it is written to the page open on the tablet now (group numbers cannot be used then; use box), or, if ThinkPaper is not open on the tablet, to the page of this session's latest submission. To answer a red-pen question: a short answer (about 80 characters or fewer) uses note, with anchor set to the number of that red-pen question; a long one uses write, also with anchor set to the number of that red-pen question. The tablet adds numbered badges itself: you do not need to draw a number to match one, and do not set write's anchor to end (number can still be used to order steps). When the user asks in red pen for an answer to be rewritten: if the red writing is on the card, follow the next sentence and add to the bottom of the card; if it is elsewhere on the page, reply with a new write (anchor set to that red-pen writing), and the user erases the old one. When the user writes a comment in red pen on a long answer's card (the message attaches that card's image and says \"the card at numbered badge n\"): respond with write, with card set to n and q set to the red writing as you read it; this text is added at the bottom of that card, with no new numbered badge. To rewrite the whole answer, also write the rewritten version below. When the user writes in red pen on (or right next to) a short note on the page, that short note stays on the page, and the writing process says which note that red-pen group is written on: answer it like any other red-pen question, with anchor set to that red-pen group (for red writing on a card that was folded from a short note earlier, answer as for cards above). When the user adopts suggestions on a document (\"Decisions on suggestions\" in the message): first call ink_edit (it asks the user on the tablet whether to overwrite or save a copy, and makes a backup first), edit the file at the path it returns, import the edited file with ink_import, and finally report with result, one by one, whether each change was made.",
        "codex": "Writes your answer back onto ThinkPaper on the user's tablet, where it appears in blue handwriting. ThinkPaper decides where to put it; you only need to point anchor at the right place. write: a long answer (can have several paragraphs, with \\n for line breaks; a line on its own written as $$…$$ is typeset as a formula), used instead of answering in the session: set anchor to the red-pen writing you are answering (or the ink it refers to), and q to the question's original text. In a blank notebook, if the answer is not too long (about 10 lines or fewer) and there is room nearby, ThinkPaper places it on the page beside what it answers (joined by a thin line; if the user's later writing covers it, it folds back into a numbered badge); otherwise the tablet adds a numbered badge there, and the user taps the badge to see the full text, which takes no room on the page. To say where you want it, use place (right/below/left/above, or a pixel box in the message image); ThinkPaper tries there first and, if it does not fit, searches as usual. To keep it folded, use fold: true. On document pages and pushed pages it is always a numbered badge. note/question: a short note (about 80 characters or fewer; if it is longer, ThinkPaper folds it into a numbered-badge card, and the tool result says so), joined by a thin line to the ink it points to: in a blank notebook, ThinkPaper finds empty space nearby for it, and if the user's later writing covers it, it folds into a small blue dot (tap to show it); on document pages and pushed pages, notes are lined up in a column on the right. underline/circle/arrow: marks drawn on the ink. read: your reading (transcription) of a group of handwriting (transcribe exactly as written; do not translate or explain), with anchor set to the group number. Every time you reply, send one read for each red-pen group, each group you respond to this time, and each group listed in the message under \"Groups without a reading yet\" (when the user turns on \"What AI read\" on the tablet, readings show in small grey text under those strokes; the tool result names any groups you missed). anchor/from/to use the group numbers in the message image (g1, g2, …); to point at printed text or a place with no number, use box (pixel coordinates [x0,y0,x1,y1] in that page's image in the message; page coordinates when no submission is given). To reply to a submission, include its submission. Without submission, it is written to the page open on the tablet now (group numbers cannot be used then; use box), or, if ThinkPaper is not open on the tablet, to the page of this session's latest submission. To answer a red-pen question: a short answer (about 80 characters or fewer) uses note, with anchor set to the number of that red-pen question; a long one uses write, also with anchor set to the number of that red-pen question. The tablet adds numbered badges itself: you do not need to draw a number to match one, and do not set write's anchor to end (number can still be used to order steps). When the user asks in red pen for an answer to be rewritten: if the red writing is on the card, follow the next sentence and add to the bottom of the card; if it is elsewhere on the page, reply with a new write (anchor set to that red-pen writing), and the user erases the old one. When the user writes a comment in red pen on a long answer's card (the message attaches that card's image and says \"the card at numbered badge n\"): respond with write, with card set to n and q set to the red writing as you read it; this text is added at the bottom of that card, with no new numbered badge. To rewrite the whole answer, also write the rewritten version below. When the user writes in red pen on (or right next to) a short note on the page, that short note stays on the page, and the writing process says which note that red-pen group is written on: answer it like any other red-pen question, with anchor set to that red-pen group (for red writing on a card that was folded from a short note earlier, answer as for cards above). When the user adopts suggestions on a document (\"Decisions on suggestions\" in the message): first call ink_edit (it asks the user on the tablet whether to overwrite or save a copy, and makes a backup first), edit the file at the path it returns, import the edited file with ink_import, and finally report with result, one by one, whether each change was made.",
        "agy": "Writes answers and notes back onto the ThinkPaper page (in blue handwriting). To answer a red-pen question: a short answer (about 80 characters or fewer) uses note, a long one uses write (anchor set to the red-pen group number, q set to the question's original text). Every time you reply, send one read for each red-pen group, each group you respond to, and each group listed in the message under \"Groups without a reading yet\" (anchor set to the group number, text transcribed exactly as handwritten). When replying to a submission, always include its submission number."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "submission": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "The submission number given in the [ThinkPaper] message. If omitted, writes to the page open on the tablet now (group numbers cannot be used then; use box in page coordinates), or, if ThinkPaper is not open on the tablet, to the page of this session's latest submission",
              "agy": "The submission number given in the [ThinkPaper] message. If omitted, writes to the page open on the tablet now"
            }
          }
        },
        "page": {
          "type": "number",
          "description": {
            "@host": {
              "claude,codex": "The page number in the [ThinkPaper: notebook] message (which page, counting from 1). Leave it out for a single-page submission",
              "agy": "The page number in the [ThinkPaper: notebook] message (counting from 1). Leave it out for a single-page submission"
            }
          }
        },
        "items": {
          "type": "array",
          "minItems": 1,
          "items": {
            "type": "object",
            "properties": {
              "type": {
                "type": "string",
                "enum": [
                  "write",
                  "note",
                  "question",
                  "underline",
                  "circle",
                  "arrow",
                  "read",
                  "suggest",
                  "tick",
                  "cross",
                  "strike",
                  "insert",
                  "wavy",
                  "highlight",
                  "brace",
                  "number",
                  "label",
                  "node",
                  "link",
                  "group",
                  "sketch",
                  "figure",
                  "formula",
                  "result"
                ],
                "description": {
                  "@host": {
                    "claude,codex": {
                      "@host": {
                        "claude": "write: a long answer (in a blank notebook, placed on the page when it is not too long and there is room nearby; otherwise the tablet adds a numbered badge at anchor, and the user taps it to see the full text; place says where you want it, fold keeps it folded); note: a short note (about 80 characters or fewer; a longer one is folded into a numbered-badge card; joined by a thin line to the ink anchor points to, and ThinkPaper finds the position itself); question: a short note written as a question; underline: an underline; circle: a circle around it; arrow: an arrow (from, to; joins two places); read: your reading of a group of handwriting (anchor set to the group number; transcribe exactly as written; shown under those strokes when the user turns on \"What AI read\"); suggest: a change that needs the user's approval before it is made, only for printed content on document pages and pushed pages (it boxes the anchor/box area, text says what to change it to, and the user taps ✓/×; one that points at handwriting or is in a blank notebook is drawn only as a short note). Correction marks (all drawn on the anchor/box area; mark only what matters): tick: correct ✓ (only when the user asks whether something is right, or for a key step); cross: wrong ✗ (text gives one sentence on why); strike: strikethrough, for what should be deleted (text says what to change it to or why to delete it); insert: caret ^, for what is missing (text gives the words to add); wavy: a wavy line for something doubtful (text gives one sentence with the doubt); highlight: highlighter, for what is key; brace: a brace around several lines, for merging or summarizing them (text gives one sentence); number: a circled number, for ordering steps (text is 1, 2, 3); a cross, strike or wavy without text is rejected and not drawn (the tool result says which item lacks what; the other items in the same call are written as usual). Four types on a concept map (where the user joins boxed or circled words with arrows) are suggestions, drawn dashed; the user taps ✓/×, and adopted ones become solid: label adds a relation word to an arrow the user drew (anchor set to that arrow, text a word or two), node suggests adding a concept (text is the concept, anchor is what to put it next to, links lists the groups to connect it to), link suggests adding a line (from, to set to group numbers, text is the relation word), group suggests putting several into one category (anchors lists those groups, text is the category name); on a concept map, mark a wrong line with cross on that line, use question for doubts, and circle for the central concept. sketch: a hand-drawn-style diagram or box diagram (boxes, flows, cause and effect): give only the structure (nodes, edges, groups), no coordinates, and ThinkPaper lays it out; text can be a one-sentence caption; ThinkPaper places it beside what anchor/box points to, where it does not cover writing (in a blank notebook it tries the right first, then below; on document pages and pushed pages, below); with anchor set to end or left out, it goes after the page's content. figure: an image you generate on the computer (for things that must be accurate, such as data plots or function curves, drawn as PNG or SVG with matplotlib or similar): path is the file path, text a one-sentence caption; placed the same way as sketch. formula: a typeset formula (tex is LaTeX, without $), placed the same way as sketch and typeset as math on the tablet. result: reports whether one adopted change was made (after ink_edit → edit the file → ink_import): anchor is the s number, ok is true / false, and if it was not made, text gives one sentence on why; ones you do not report are listed in later messages",
                        "codex": "write: a long answer (in a blank notebook, placed on the page when it is not too long and there is room nearby; otherwise the tablet adds a numbered badge at anchor, and the user taps it to see the full text; place says where you want it, fold keeps it folded); note: a short note (about 80 characters or fewer; a longer one is folded into a numbered-badge card; joined by a thin line to the ink anchor points to, and ThinkPaper finds the position itself); question: a short note written as a question; underline: an underline; circle: a circle around it; arrow: an arrow (from, to; joins two places); read: your reading of a group of handwriting (anchor set to the group number; transcribe exactly as written; shown under those strokes when the user turns on \"What AI read\" on the tablet); suggest: a change that needs the user's approval before it is made, only for printed content on document pages and pushed pages (it boxes the anchor/box area, text says what to change it to, and the user taps ✓/×; one that points at handwriting or is in a blank notebook is drawn only as a short note). Correction marks (all drawn on the anchor/box area; mark only what matters): tick: correct ✓ (only when the user asks whether something is right, or for a key step); cross: wrong ✗ (text gives one sentence on why); strike: strikethrough, for what should be deleted (text says what to change it to or why to delete it); insert: caret ^, for what is missing (text gives the words to add); wavy: a wavy line for something doubtful (text gives one sentence with the doubt); highlight: highlighter, for what is key; brace: a brace around several lines, for merging or summarizing them (text gives one sentence); number: a circled number, for ordering steps (text is 1, 2, 3); a cross, strike or wavy without text is rejected and not drawn (the tool result says which item lacks what; the other items in the same call are written as usual). Four types on a concept map (where the user joins boxed or circled words with arrows) are suggestions, drawn dashed; the user taps ✓/×, and adopted ones become solid: label adds a relation word to an arrow the user drew (anchor set to that arrow, text a word or two), node suggests adding a concept (text is the concept, anchor is what to put it next to, links lists the groups to connect it to), link suggests adding a line (from, to set to group numbers, text is the relation word), group suggests putting several into one category (anchors lists those groups, text is the category name); on a concept map, mark a wrong line with cross on that line, use question for doubts, and circle for the central concept. sketch: a hand-drawn-style diagram or box diagram (boxes, flows, cause and effect): give only the structure (nodes, edges, groups), no coordinates, and ThinkPaper lays it out; text can be a one-sentence caption; ThinkPaper places it beside what anchor/box points to, where it does not cover writing (in a blank notebook it tries the right first, then below; on document pages and pushed pages, below); with anchor set to end or left out, it goes after the page's content. figure: an image you generate on the computer (for things that must be accurate, such as data plots or function curves, drawn as PNG or SVG with matplotlib or similar): path is the file path, text a one-sentence caption; placed the same way as sketch. formula: a typeset formula (tex is LaTeX, without $), placed the same way as sketch and typeset as math on the tablet. result: reports whether one adopted change was made (after ink_edit → edit the file → ink_import): anchor is the s number, ok is true / false, and if it was not made, text gives one sentence on why; ones you do not report are listed in later messages"
                      }
                    }
                  }
                }
              },
              "text": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "The text for write/note/question/read; for suggest, what to change it to (such as \"Change to: …\" or \"Delete this sentence\", at most 120 characters); for correction marks, one sentence beside the mark (at most 40 characters), where for insert it is the words to add and for number it is the number; arrow can carry a label of at most 8 characters"
                  }
                }
              },
              "q": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "When write answers a red-pen question: the question's original text (transcribed as the user wrote it), shown at the top of the opened card and still visible after the user erases the red writing. With card: the red writing on the card as you read it, shown before the added text"
                  }
                }
              },
              "card": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "When write responds to red writing the user put on a long answer's card (or on a card folded from a short note earlier): that card's numbered badge n (the message says \"the card at numbered badge n\"). With it, this text is added at the bottom of that card, with no new numbered badge"
                  }
                }
              },
              "place": {
                "anyOf": {
                  "@host": {
                    "claude,codex": [
                      {
                        "type": "string",
                        "enum": [
                          "right",
                          "below",
                          "left",
                          "above"
                        ]
                      },
                      {
                        "type": "array",
                        "items": {
                          "type": "number"
                        },
                        "minItems": 4,
                        "maxItems": 4
                      }
                    ]
                  }
                },
                "description": {
                  "@host": {
                    "claude,codex": "write: where on the page you want this text placed: right, below, left or above what it answers, or a pixel box [x0,y0,x1,y1] in that page's image in the message. ThinkPaper tries there first; if it does not fit (it would cover the user's writing or other blue ink, or go off the page), it searches as usual, and if nothing fits it becomes a numbered badge. Left out, ThinkPaper decides"
                  }
                },
                "type": {
                  "@host": {
                    "agy": "string"
                  }
                },
                "enum": {
                  "@host": {
                    "agy": [
                      "right",
                      "below",
                      "left",
                      "above"
                    ]
                  }
                }
              },
              "fold": {
                "type": "boolean",
                "description": {
                  "@host": {
                    "claude,codex": "write: true keeps this one folded: only a numbered badge, which the user taps to read; it is not placed on the page"
                  }
                }
              },
              "anchor": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "A group number such as g3; when a group is split into several lines (the message says \"split into N lines\"), g3:1 means its line 1. For read, the group (or line) you read; for write, the red-pen writing you answer (or the ink it refers to): the numbered badge goes to its right, and do not use end. sketch, figure and formula can use end to go after the page's content"
                  }
                }
              },
              "from": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "Start group number for arrow/link"
                  }
                }
              },
              "to": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "End group number for arrow/link"
                  }
                }
              },
              "anchors": {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": {
                  "@host": {
                    "claude,codex": "group: the numbers of the groups to put into one category"
                  }
                }
              },
              "links": {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": {
                  "@host": {
                    "claude,codex": "node: the numbers of the groups the new concept should connect to"
                  }
                }
              },
              "ok": {
                "type": "boolean",
                "description": {
                  "@host": {
                    "claude,codex": "result: true if the change was made, false if not"
                  }
                }
              },
              "tex": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "LaTeX for formula (without $), such as \\frac{a+b}{2}"
                  }
                }
              },
              "nodes": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "Nodes for sketch: each is a string (the node's text) or {id, text, shape}. Keep the text short (at most 12 characters). shape round draws an ellipse; the default is a box. At most 24"
                  }
                },
                "items": {
                  "type": {
                    "@host": {
                      "agy": "object"
                    }
                  },
                  "properties": {
                    "@host": {
                      "agy": {
                        "id": {
                          "type": "string"
                        },
                        "text": {
                          "type": "string"
                        },
                        "shape": {
                          "type": "string",
                          "enum": [
                            "box",
                            "round"
                          ]
                        }
                      }
                    }
                  },
                  "required": {
                    "@host": {
                      "agy": [
                        "text"
                      ]
                    }
                  },
                  "anyOf": {
                    "@host": {
                      "claude,codex": [
                        {
                          "type": "string"
                        },
                        {
                          "type": "object",
                          "properties": {
                            "id": {
                              "type": "string"
                            },
                            "text": {
                              "type": "string"
                            },
                            "shape": {
                              "type": "string",
                              "enum": [
                                "box",
                                "round"
                              ]
                            }
                          },
                          "required": [
                            "text"
                          ]
                        }
                      ]
                    }
                  }
                }
              },
              "edges": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "Edges for sketch (with arrows): from and to are a node's id or text, text is a relation word of a word or two, dash true draws a dashed line. At most 40"
                  }
                },
                "items": {
                  "type": "object",
                  "properties": {
                    "from": {
                      "type": "string"
                    },
                    "to": {
                      "type": "string"
                    },
                    "text": {
                      "type": "string"
                    },
                    "dash": {
                      "type": "boolean"
                    }
                  },
                  "required": [
                    "from",
                    "to"
                  ]
                }
              },
              "groups": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "Groups for sketch: nodes lists the nodes in the group, text is the group name; drawn as a dashed box"
                  }
                },
                "items": {
                  "type": "object",
                  "properties": {
                    "nodes": {
                      "type": "array",
                      "items": {
                        "type": "string"
                      }
                    },
                    "text": {
                      "type": "string"
                    }
                  },
                  "required": [
                    "nodes"
                  ]
                }
              },
              "dir": {
                "type": "string",
                "enum": [
                  "LR",
                  "TB"
                ],
                "description": {
                  "@host": {
                    "claude,codex": "sketch: lay out left to right (LR) or top to bottom (TB). Left out, up to four levels go left to right"
                  }
                }
              },
              "path": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "figure: the image file path (PNG, JPG, SVG; relative paths are relative to the current project folder)"
                  }
                }
              },
              "w": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "Old sketch format: width of the coordinate range, default 600"
                  }
                }
              },
              "h": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "Old sketch format: height of the coordinate range, default 300"
                  }
                }
              },
              "shapes": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "Old sketch format (use nodes/edges/groups when you can): shapes, all coordinates within w × h: line (pts polyline, arrow draws arrowheads, dash dashed, text written beside the middle), curve (pts, a smooth curve through these points), rect (x, y, w, h, text written in the middle of the box), ellipse (cx, cy, rx, ry, text), text (x, y is the left end of the line of text, vertically centred, size font size default 20), axes (x, y, w, h axes, origin at the bottom left, xlabel, ylabel)",
                    "agy": "Shapes for the old sketch format. For structure diagrams, prefer nodes and edges."
                  }
                },
                "items": {
                  "type": "object",
                  "properties": {
                    "type": {
                      "type": "string",
                      "enum": [
                        "line",
                        "curve",
                        "rect",
                        "ellipse",
                        "text",
                        "axes"
                      ]
                    },
                    "pts": {
                      "type": "array",
                      "items": {
                        "type": "array",
                        "items": {
                          "type": "number"
                        },
                        "minItems": 2,
                        "maxItems": 2
                      }
                    },
                    "x": {
                      "type": "number"
                    },
                    "y": {
                      "type": "number"
                    },
                    "w": {
                      "type": "number"
                    },
                    "h": {
                      "type": "number"
                    },
                    "cx": {
                      "type": "number"
                    },
                    "cy": {
                      "type": "number"
                    },
                    "rx": {
                      "type": "number"
                    },
                    "ry": {
                      "type": "number"
                    },
                    "text": {
                      "type": "string"
                    },
                    "size": {
                      "type": "number"
                    },
                    "xlabel": {
                      "type": "string"
                    },
                    "ylabel": {
                      "type": "string"
                    },
                    "arrow": {
                      "type": "string",
                      "enum": [
                        "end",
                        "start",
                        "both"
                      ]
                    },
                    "dash": {
                      "type": "boolean"
                    }
                  },
                  "required": [
                    "type"
                  ]
                }
              },
              "box": {
                "type": "array",
                "items": {
                  "type": "number"
                },
                "minItems": {
                  "@host": {
                    "claude,codex": 4
                  }
                },
                "maxItems": {
                  "@host": {
                    "claude,codex": 4
                  }
                },
                "description": {
                  "@host": {
                    "claude,codex": "A pixel box [x0,y0,x1,y1] in that page's image in the message"
                  }
                }
              },
              "@order": {
                "@host": {
                  "agy": [
                    "type",
                    "text",
                    "q",
                    "card",
                    "place",
                    "fold",
                    "anchor",
                    "from",
                    "to",
                    "anchors",
                    "links",
                    "ok",
                    "tex",
                    "nodes",
                    "edges",
                    "groups",
                    "dir",
                    "w",
                    "h",
                    "shapes",
                    "path",
                    "box"
                  ]
                }
              }
            },
            "required": [
              "type"
            ]
          }
        }
      },
      "required": [
        "items"
      ]
    }
  },
  "ink_show": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Pushes a file to ThinkPaper on the user's tablet as a page, for the user to write on, mark up, and send back: pushed pages go into the notebook for this session's project folder (by default named \"Pushed · <folder name>\"; created if it does not exist), and what the user writes on the page is sent back to you. Supports images (png/jpg), PDF, Word and PPT (choose the page with page), SVG, and text/code files (laid out as one page; page means which block of 70 lines). To let the user page through and write on a whole document, use ink_import.",
        "codex": "Pushes a file to ThinkPaper on the user's tablet as a page, for the user to write on, mark up, and send back: pushed pages go into the notebook for this session's project folder (by default named \"Pushed · <folder name>\"; created if it does not exist), and what the user sends from the page by tapping AI comes back to you (collect it with ink_wait). Supports images (png/jpg), PDF, Word and PPT (choose the page with page), SVG, and text/code files (laid out as one page; page means which block of 70 lines). To let the user page through and write on a whole document, use ink_import.",
        "agy": "Pushes a file to ThinkPaper on the tablet as a page, for the user to write on, mark up, and send back to this session. Supports images (png/jpg/svg), PDF, Word, PPT (choose the page with page) and text/code files (page means which block of 70 lines). Relative paths are resolved against this session's project folder."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": "File path (relative paths are resolved against the current project folder)"
        },
        "page": {
          "type": "number",
          "description": {
            "@host": {
              "claude,codex": "Page number for PDF, Word or PPT (counting from 1), or which block of 70 lines for a text file",
              "agy": "PDF/Word/PPT page number (from 1), or which block of 70 lines for a text file"
            }
          }
        },
        "title": {
          "type": "string",
          "description": "Title shown on the tablet"
        }
      },
      "required": [
        "path"
      ]
    }
  },
  "ink_snapshot": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Takes a snapshot of the page currently open in ThinkPaper on the user's tablet (the page image, stroke sheet and writing process). Use it when the user says something in the session like \"look at what I wrote on the page\". Returns image paths; view them with Read afterwards. Needs ThinkPaper open on the tablet.",
        "codex": "Takes a snapshot of the page currently open in ThinkPaper on the user's tablet (the page image, stroke sheet and writing process). Use it when the user says something in the session like \"look at what I wrote on the page\". The images are attached to the result, with their paths given too. Needs ThinkPaper open on the tablet.",
        "agy": "Takes a snapshot of the page open in ThinkPaper on the tablet (image paths and the writing process); view it with read_file afterwards. Needs ThinkPaper open on the tablet."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "@host": {
          "claude,codex": {}
        }
      }
    }
  },
  "ink_import": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude,codex": "Imports a whole document into ThinkPaper on the user's tablet as a notebook the user can page through and write on: PDF, PPT/PPTX, Word (DOC/DOCX, converted with Office on this computer), EPUB, images, Markdown and plain text. Importing the same file again updates that notebook in place: pages are matched by content, the user's handwriting stays with the matching pages, and the tablet can compare the old and new versions and show what changed. To edit an imported document: before you start, call ink_edit (it asks the user whether to overwrite or save a copy, and makes a backup first), edit the file at the path it returns, then import the edited file with this tool: for overwrite, import the original file; for a saved copy, import the new file ink_edit created, and the notebook on the tablet switches to it automatically (no replace needed). Then use ink_reply's result to report whether each adopted suggestion was made. The same applies when the user types in the session asking you to edit an imported document. For a new version saved under a new file name without ink_edit (such as v47 → v48), use replace to say which notebook it replaces. To push just one page for the user to mark up, use ink_show.",
        "agy": "Imports a whole document into ThinkPaper on the tablet as a notebook to page through and write on (PDF/PPTX/DOCX/EPUB/images/Markdown/plain text). Importing the same file again updates it in place and keeps the handwriting. Call ink_edit before editing an imported document. Relative paths are resolved against this session's project folder."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": "File path (relative paths are resolved against the current project folder)"
        },
        "title": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "Name shown on the tablet; defaults to the file name",
              "agy": "Notebook name shown on the tablet; defaults to the file name"
            }
          }
        },
        "replace": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "Which existing notebook in ThinkPaper this file replaces (the notebook's name); the handwriting is kept and the old and new versions can be compared",
              "agy": "Which existing notebook in ThinkPaper to replace (notebook name)"
            }
          }
        },
        "as_new": {
          "type": "boolean",
          "description": "Create a new notebook even if this file was imported before"
        }
      },
      "required": [
        "path"
      ]
    }
  },
  "ink_scan": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Checks a whole notebook in the user's ThinkPaper: renders every page with writing on it (document or pushed pages, together with the user's handwriting and your earlier notes) as images on the computer, and returns each page's image path and writing process; then view them page by page with Read. Use it when the user says \"I wrote on several pages\" or \"look at the whole notebook\", or when you want to know which pages the user left comments on. ThinkPaper does not need to be open on the tablet.",
        "codex": "Checks a whole notebook in the user's ThinkPaper: renders every page with writing on it (document or pushed pages, together with the user's handwriting and your earlier notes) as images on the computer, and returns each page's writing process and image path; the page images are also attached to the result (with too many pages or images that are too large, only the first few are attached, and the result says so for the rest). Use it when the user says \"I wrote on several pages\" or \"look at the whole notebook\", or when you want to know which pages the user left comments on. ThinkPaper does not need to be open on the tablet.",
        "agy": "Checks every page with writing in a whole ThinkPaper notebook, renders them as images and returns each page's path and writing process; then view them page by page with read_file. ThinkPaper does not need to be open on the tablet."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "nb": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "Notebook: its name (such as a PPT file name, or \"Pushed · <folder name>\", the notebook that holds pushed pages) or its id (scratch = the Scratchpad, book:filename.pdf). If omitted, the notebook open on the tablet now",
              "agy": "Notebook name or id (scratch / book:...). If omitted, checks the current notebook"
            }
          }
        },
        "pages": {
          "type": "array",
          "items": {
            "type": "number"
          },
          "description": "Only these pages (counting from 1). If omitted, all pages with writing"
        },
        "only_new": {
          "type": "boolean",
          "description": "Only pages with new ink since you last looked"
        },
        "region": {
          "type": "array",
          "items": {
            "type": "number"
          },
          "minItems": {
            "@host": {
              "claude,codex": 2
            }
          },
          "maxItems": {
            "@host": {
              "claude,codex": 2
            }
          },
          "description": {
            "@host": {
              "claude,codex": "With a single page: crop only the band between page coordinates y0–y1 and enlarge it",
              "agy": "With a single page: crop only the band [y0, y1] in page coordinates and enlarge it"
            }
          }
        }
      }
    }
  },
  "ink_confirm": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Ask about handwriting that cannot be read reliably from the image itself and that affects the meaning; when the image is clear, go by the image. Only for red-pen questions you still have to answer this time, numbers and symbols you will put into calculations, and content you will use to edit files: if your reading clearly differs from the computer's recognition in the message on content words, numbers or symbols, do not guess from context. Use mcp__inkpad__ink_confirm, combining your questions into one call per round, at most three places, and answer after you get the reply. Do not ask when only punctuation or filler words differ; read other drafts and background from the image, and state your assumption when unsure. The tablet card shows a crop, your reading and the alternatives; the user can tap one or correct it by hand. Waits at most about 45 seconds for the user's answer; later answers arrive as a new message.",
        "codex": "When the image is clear, go by the image. Only for handwriting that cannot be read reliably from the image itself and that affects the meaning (characters, symbols, subscripts, numbers), show a confirmation card on the tablet: it shows a crop of that area, your reading and the alternatives, and the user taps one or corrects it by hand. Waits for the user's answer (at most about 45 seconds) and returns the user's reading. If there is no answer yet, collect later answers as the result says. You can ask about several places at once.",
        "agy": "When the image is clear, go by the image. Only for handwriting that cannot be read reliably from the image itself and that affects the meaning (characters, symbols, subscripts, numbers), show a confirmation card on the tablet (with a crop and alternatives). When the tablet is online, waits at most about 45 seconds; on timeout or when the tablet is offline, the card stays on the tablet, and later answers arrive automatically as a new message."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "submission": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "The submission number in the [ThinkPaper] message. If omitted, the page open on the tablet now",
              "agy": "The submission number in the [ThinkPaper] message"
            }
          }
        },
        "page": {
          "type": "number",
          "description": "The page number in a whole-notebook check message (counting from 1)"
        },
        "questions": {
          "type": "array",
          "minItems": 1,
          "maxItems": {
            "@host": {
              "claude": 3,
              "codex,agy": 6
            }
          },
          "items": {
            "type": "object",
            "properties": {
              "anchor": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "Group number, such as g3",
                    "agy": "Stroke group number, such as g3"
                  }
                }
              },
              "box": {
                "type": "array",
                "items": {
                  "type": "number"
                },
                "minItems": {
                  "@host": {
                    "claude,codex": 4
                  }
                },
                "maxItems": {
                  "@host": {
                    "claude,codex": 4
                  }
                },
                "description": {
                  "@host": {
                    "claude,codex": "When there is no number: a pixel box [x0,y0,x1,y1] in the image",
                    "agy": "With no number: a pixel box [x0, y0, x1, y1]"
                  }
                }
              },
              "guess": {
                "type": "string",
                "description": "Your reading"
              },
              "options": {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": {
                  "@host": {
                    "claude": "Other candidate readings; optional. If you give a group number, the card fills in candidates from the computer's reading of that group.",
                    "codex,agy": "Other candidate readings"
                  }
                }
              },
              "question": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "What you want to ask, such as \"Is this ρ or p?\"",
                    "agy": "What you want to ask"
                  }
                }
              }
            }
          }
        }
      },
      "required": [
        "questions"
      ]
    }
  },
  "ink_ask": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Shows a question card at the top of ThinkPaper on the user's tablet. Put everything that fits on the page onto the page (with ink_reply); use this only in two cases: a question the user must answer before you can continue (question, with 0–4 short options; the user taps one or writes on the card with the pen), and a result that does not fit on the page (result). Do not send other session content to the tablet. A question card waits about a minute and a half for the answer: if the user taps an option, it returns that option's text; if the user writes, it returns the path of an image, and you read what the user wrote from it with Read. If there is no answer after a minute and a half, stop here and wait, and do not choose for the user; the card stays on the tablet, and when the user answers, the answer arrives as a new message ([ThinkPaper: answer]). The user may also tap Ignore and not answer: the result tells you, and do not ask an ignored question again. A result card returns as soon as it is sent; it disappears when the user taps Got it after reading, so you do not need to wait. When ThinkPaper is not open on the tablet, the card is not sent and you are told at once: ask or say it in the session instead.",
        "codex": "Shows a question card at the top of ThinkPaper on the user's tablet. Put everything that fits on the page onto the page (with ink_reply); use this only in two cases: a question the user must answer before you can continue (question, with 0–4 short options; the user taps one or writes on the card with the pen), and a result that does not fit on the page (result). Do not send other session content to the tablet. A question card waits about a minute and a half for the answer: if the user taps an option, it returns that option's text; if the user writes, it returns that image (attached to the result, with its path given too), and you read what the user wrote from the image. If there is no answer after a minute and a half, the card stays on the tablet. Do not choose for the user; collect later answers as the result says. The user may also tap Ignore and not answer: the result tells you, and do not ask an ignored question again. A result card returns as soon as it is sent; it disappears when the user taps Got it after reading, so you do not need to wait. When ThinkPaper is not open on the tablet, the card is not sent and you are told at once: ask or say it in the session instead.",
        "agy": "Shows a question card (question, 0–4 short options or a handwritten answer) or a result card (result, for a result that does not fit on the page) in the top bar of ThinkPaper on the tablet. Give only one of question and result. When the tablet is offline, no card is sent, and it returns at once, telling you to talk in the session instead."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "question": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "One sentence for the user to answer (question card). Give only one of this and result",
              "agy": "One sentence for the user to answer (either this or result)"
            }
          }
        },
        "options": {
          "type": "array",
          "items": {
            "type": "string"
          },
          "maxItems": 4,
          "description": {
            "@host": {
              "claude,codex": "0–4 short options (a few words each); the user taps one. Without options, the user can only answer by hand",
              "agy": "0–4 short options"
            }
          }
        },
        "handwrite": {
          "type": "boolean",
          "description": {
            "@host": {
              "claude,codex": "Whether the user can answer by writing on the card with the pen; default yes. Set false to allow only tapping an option (then give options)",
              "agy": "Whether a handwritten answer is allowed; default true"
            }
          }
        },
        "result": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "A result that does not fit on the page (result card; can have several paragraphs, with \\n for line breaks). Give only one of this and question",
              "agy": "Content of a result card, for a result that does not fit on the page (either this or question)"
            }
          }
        }
      }
    }
  },
  "ink_edit": {
    "isDeferred": {
      "@host": {
        "claude": false
      }
    },
    "description": {
      "@host": {
        "claude": "Call this before you edit a document on the user's computer that has been imported into ThinkPaper (the original file behind document pages the user sent, or one the user named in the session): call it once each round before you start editing. Handle one file per call: several edits to the same file in one round need only one call, two files need two calls, and call again in the next round if you edit again. Without mode: asks at the top of the user's tablet \"overwrite the original file, or save a copy?\" and waits about a minute and a half for the user to choose. If the user has not chosen yet, stop here and wait: do not choose for the user, and do not touch this file yet; when the user chooses, it arrives as a new message, and then call again with mode. If the user taps Ignore, do not edit this file this time. When ThinkPaper is not open on the tablet, you are told at once: ask the user in the session, then call with mode. With mode, no card is shown and it is done directly: overwrite first backs up the original file, and then you edit the original file itself; saveas saves a copy next to the original (such as v47 → v48) and returns the new file's path, and you edit this new file and leave the original alone. With the backup, the user can revert on the tablet. After you finish editing the file at the returned path: import the edited file with ink_import (the notebook on the tablet is replaced in place by the new version; for a saved copy, the notebook switches to the new file), and report each adopted suggestion with ink_reply's result, saying whether it was made. When the user types in the session asking you to edit an imported document, call this first too: if the user already said overwrite or save a copy, include mode; if not, ask the user in the session. Backups are in keep in ThinkPaper's data folder (one level above the submissions folder that holds the message's images): go there when the user wants an old version or the original from before the first edit; putting one back over the current file also counts as editing a file, so call this first as usual, then overwrite with the backup's content.",
        "codex": "Call this before you edit a document on the user's computer that has been imported into ThinkPaper (the original file behind document pages the user sent, or one the user named in the session): call it once each round before you start editing. Handle one file per call: several edits to the same file in one round need only one call, two files need two calls, and call again in the next round if you edit again. Without mode: asks at the top of the user's tablet \"overwrite the original file, or save a copy?\" and waits about a minute and a half for the user to choose. If the user has not chosen yet, do not touch this file yet. Collect the later choice as the result says, and then call again with mode. If the user taps Ignore, do not edit this file this time. When ThinkPaper is not open on the tablet, you are told at once: ask the user in the session, then call with mode. With mode, no card is shown and it is done directly: overwrite first backs up the original file, and then you edit the original file itself; saveas saves a copy next to the original (such as v47 → v48) and returns the new file's path, and you edit this new file and leave the original alone. With the backup, the user can revert on the tablet. After you finish editing the file at the returned path: import the edited file with ink_import (the notebook on the tablet is replaced in place by the new version; for a saved copy, the notebook switches to the new file), and report each adopted suggestion with ink_reply's result, saying whether it was made. When the user types in the session asking you to edit an imported document, call this first too: if the user already said overwrite or save a copy, include mode; if not, ask the user in the session. Backups are in keep in ThinkPaper's data folder (one level above the submissions folder that holds the message's images): go there when the user wants an old version or the original from before the first edit; putting one back over the current file also counts as editing a file, so call this first as usual, then overwrite with the backup's content.",
        "agy": "Call this before editing an original document on the computer that has been imported into ThinkPaper. Without mode, asks \"overwrite the original file, or save a copy?\" in the tablet's top bar and waits at most about 90 seconds; with mode (overwrite / saveas), it backs up or saves a copy directly and returns the path of the file to edit."
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "Path of the original file to edit (relative paths are resolved against the current project folder)",
              "agy": "Path of the original file to edit (relative paths are resolved against the current project folder)"
            }
          }
        },
        "mode": {
          "type": "string",
          "enum": [
            "overwrite",
            "saveas"
          ],
          "description": {
            "@host": {
              "claude,codex": "Set this when the user has already said which: overwrite overwrites the original file (backed up first), saveas saves a copy (you edit the new file). Left out, the user is asked on the tablet",
              "agy": "Set to overwrite or saveas when the user has clearly chosen; leave it out otherwise"
            }
          }
        }
      },
      "required": [
        "path"
      ]
    }
  },
  "@order": {
    "@host": {
      "agy": [
        "ink_connect",
        "ink_reply",
        "ink_show",
        "ink_import",
        "ink_snapshot",
        "ink_scan",
        "ink_confirm",
        "ink_ask",
        "ink_edit"
      ]
    }
  }
}
