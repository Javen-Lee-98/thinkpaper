export default {
  "ink_connect": {
    "@host": {
      "codex,agy": {
        "description": {
          "@host": {
            "codex": "用户输入 /ink、ink，或说「接上草稿纸」「连上草稿纸」「看草稿纸」时调它，接上时填 about。连接这个对话，报告平板状态和手边排着几页；不等待交页，马上返回。结果会告诉你下一步做什么。",
            "agy": "用户打 /ink 或说「接上草稿纸」「看草稿纸」时调它，接上这个对话并报告平板现状；接上时填 about。action 支持：connect（接入并保活，默认）、here（把平板当前本子改发到本对话）、off（断开并从平板列表撤下）、status（只查状态）、stop（停止服务）。瞬时返回，不阻塞等待。"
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
                  "description": "动作类型，默认 connect"
                }
              }
            },
            "language": {
              "@host": {
                "codex": {
                  "type": "string",
                  "enum": ["en", "zh"],
                  "description": "Set to en for English conversations or zh for Chinese. Match the user's requested language for connection status, wake messages and replies. Omit to keep the current setting (initially zh)."
                }
              }
            },
            "about": {
              "type": "string",
              "description": "一句话说这个对话在做什么，二十个字以内，例如『整理第三章的证明』。显示在用户平板的对话列表里，帮用户认出这个对话。不要写用户的隐私、密钥、路径。"
            }
          }
        }
      }
    }
  },
  "ink_wait": {
    "@host": {
      "codex": {
        "description": "等用户在平板的草稿纸上点「AI」交来的下一页（也可能是别的草稿纸消息：问话卡片、确认卡片晚到的回答，撤回修改的通知）。用户说「等我在草稿纸上写的」、有【草稿纸】新消息叫你来取，或 ink_connect 说手边排着页时调它。取到的消息照固定规则看，用 ink_reply 写回，这一页的图、字帖（有卡片的连卡片的图）附在结果里；第一次还会在前面附上草稿纸的固定规则。手边没有投递时，结果会说已经接上、这一轮可以结束，或让你再调一次接着等。用户在对话里说了话，先回应用户。",
        "inputSchema": {
          "type": "object",
          "properties": {
            "timeout": {
              "type": "number",
              "description": "最多等多少秒，默认 45，最多 290（Antigravity 客户端默认和上限都是 170）；一般不用填"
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
        "claude": "把回答写回用户平板上的草稿纸，以蓝色手写体出现。放在哪由草稿纸定，你只要把 anchor 指对。write：长的回答（可多段，用 \\n 换行；单独一行写成 $$…$$ 的排成公式），用来代替在对话里回答：anchor 填所答的那条红笔（或它讲的那处笔迹），q 填问题原文；空白本子里这段话不太长（约 10 行以内）、旁边又有空，草稿纸把它摊在纸上所答内容的旁边（细线连过去；被用户后来写的字压到就收回圈号）；否则平板在那里标一个圈号，用户点圈号才看到全文，不占纸面。想放在哪用 place（right/below/left/above，或消息图里的像素框），草稿纸先试那里、放不下照常找；只想收着用 fold: true；文档页和推送页上一律是圈号；note/question：短批注（约 40 字以内；写长了草稿纸会把它收成圈号卡片，工具结果里会说），用细线连到所指的笔迹：空白本子里草稿纸在旁边找空白放下，后来被用户写的字压到就收成一个小蓝点（点一下浮出），文档页和推送页上排在右边一栏；underline/circle/arrow：画在笔迹上的标记；read：你对一组手写的读法（照写的原样转写，不翻译、不解释），anchor 填组号，每次回都把红笔那几组、这次回应到的那几组和消息里列出的「还没有读法的组」的读法各交一条（用户打开「AI 读到了什么」时，读法以灰色小字显示在那几笔下面；漏了的组，工具结果里会点名）。anchor/from/to 用消息图片里的笔迹编号（g1、g2……）；指向印刷文字或无编号处时用 box（消息里那一页的图里的像素坐标 [x0,y0,x1,y1]；不给 submission 时为页面坐标）。回某次投递就带上它的 submission；不给 submission 就写到平板当前打开的那一页（这时笔迹编号用不了，用 box），平板没打开时写到这个对话最近一次投递的那一页。回答红笔问题：短的（约 40 字以内）用 note，anchor 填那个红笔问题的编号；长的用 write，anchor 也填那个红笔问题的编号。圈号是平板自己标的，不用另画 number 去配，write 的 anchor 也不要写 end（number 仍可用来给步骤排顺序）。用户用红笔要你改写某条回答：红字写在卡片上的，照下一句接在卡片下面；写在纸上别处的，回一条新的 write（anchor 填那条红笔），旧的那条用户自己擦。用户在长回答的卡片上用红笔写了批注（消息里附那张卡片的图，写着「圈号 n 的卡片」）：回应用 write，card 填 n，q 填你读到的那句红字，这段接在那张卡片最下面，不出新的圈号；要改写整段，也把改好的写在下面。用户在纸上的短批注上（或紧挨着它）用红笔写了字时，那条短批注照旧留在纸上，书写过程里写明那组红笔写在哪条批注上：照别的红笔问题回，anchor 填那组红笔（以前由短批注收成的卡片上的红字，照上面卡片的办法回）。用户采纳了文档上的修改建议（消息里「修改建议的决定」）：先调 ink_edit（在平板上问用户覆盖还是另存，并先备份），按它返回的路径改，用 ink_import 导入改好的那个文件，最后用 result 逐条回报改成了没有。",
        "codex": "把回答写回用户平板上的草稿纸，以蓝色手写体出现。放在哪由草稿纸定，你只要把 anchor 指对。write：长的回答（可多段，用 \\n 换行；单独一行写成 $$…$$ 的排成公式），用来代替在对话里回答：anchor 填所答的那条红笔（或它讲的那处笔迹），q 填问题原文；空白本子里这段话不太长（约 10 行以内）、旁边又有空，草稿纸把它摊在纸上所答内容的旁边（细线连过去；被用户后来写的字压到就收回圈号）；否则平板在那里标一个圈号，用户点圈号才看到全文，不占纸面。想放在哪用 place（right/below/left/above，或消息图里的像素框），草稿纸先试那里、放不下照常找；只想收着用 fold: true；文档页和推送页上一律是圈号；note/question：短批注（约 40 字以内；写长了草稿纸会把它收成圈号卡片，工具结果里会说），用细线连到所指的笔迹：空白本子里草稿纸在旁边找空白放下，后来被用户写的字压到就收成一个小蓝点（点一下浮出），文档页和推送页上排在右边一栏；underline/circle/arrow：画在笔迹上的标记；read：你对一组手写的读法（照写的原样转写，不翻译、不解释），anchor 填组号，每次回都把红笔那几组、这次回应到的那几组和消息里列出的「还没有读法的组」的读法各交一条（用户在平板上打开「AI 读到了什么」时，读法以灰色小字显示在那几笔下面；漏了的组，工具结果里会点名）。anchor/from/to 用消息图片里的笔迹编号（g1、g2……）；指向印刷文字或无编号处时用 box（消息里那一页的图里的像素坐标 [x0,y0,x1,y1]；不给 submission 时为页面坐标）。回某次投递就带上它的 submission；不给 submission 就写到平板当前打开的那一页（这时笔迹编号用不了，用 box），平板没打开时写到这个对话最近一次投递的那一页。回答红笔问题：短的（约 40 字以内）用 note，anchor 填那个红笔问题的编号；长的用 write，anchor 也填那个红笔问题的编号。圈号是平板自己标的，不用另画 number 去配，write 的 anchor 也不要写 end（number 仍可用来给步骤排顺序）。用户用红笔要你改写某条回答：红字写在卡片上的，照下一句接在卡片下面；写在纸上别处的，回一条新的 write（anchor 填那条红笔），旧的那条用户自己擦。用户在长回答的卡片上用红笔写了批注（消息里附那张卡片的图，写着「圈号 n 的卡片」）：回应用 write，card 填 n，q 填你读到的那句红字，这段接在那张卡片最下面，不出新的圈号；要改写整段，也把改好的写在下面。用户在纸上的短批注上（或紧挨着它）用红笔写了字时，那条短批注照旧留在纸上，书写过程里写明那组红笔写在哪条批注上：照别的红笔问题回，anchor 填那组红笔（以前由短批注收成的卡片上的红字，照上面卡片的办法回）。用户采纳了文档上的修改建议（消息里「修改建议的决定」）：先调 ink_edit（在平板上问用户覆盖还是另存，并先备份），按它返回的路径改，用 ink_import 导入改好的那个文件，最后用 result 逐条回报改成了没有。",
        "agy": "把回答和批注写回 ThinkPaper 草稿纸（蓝色手写体）。回答红笔问题：短的（约 40 字以内）用 note，长的用 write（anchor 填红笔编号，q 填问题原文）；每次回都要把红笔那几组、回应到的那几组和消息里列出的「还没有读法的组」的读法各交一条 read（anchor 填组号，text 照手写原样转写）。回某次投递时务必带上 submission 编号。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "submission": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "【草稿纸】消息里给的 submission 编号；省略则写到平板当前打开的那一页（这时笔迹编号用不了，用 box 页面坐标），平板没打开时写到这个对话最近一次投递的那一页",
              "agy": "【草稿纸】消息里给的 submission 编号；省略则写到平板当前打开那一页"
            }
          }
        },
        "page": {
          "type": "number",
          "description": {
            "@host": {
              "claude,codex": "【草稿纸·整本】消息里的页码（第几页，从 1 起）；单页投递不用填",
              "agy": "【草稿纸·整本】消息里的页码（从 1 起）；单页投递不用填"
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
                        "claude": "write 长的回答（空白本子里不太长、旁边有空时摊在纸上，否则平板在 anchor 那处标一个圈号，用户点开看全文；place 说想放哪，fold 收着）；note 短批注（约 40 字以内，写长了收成圈号卡片；用细线连到 anchor 指的笔迹，位置草稿纸自己找）；question 以问句写的短批注；underline 下划线；circle 圈出；arrow 箭头（from、to，连起两处）；read 你对一组手写的读法（anchor 填组号，照原样转写；用户打开「AI 读到了什么」时显示在那几笔下面）；suggest 要用户同意才动的一处修改，只用在文档页、推送页上印刷的内容（框住 anchor/box 那块，text 写改成什么，用户点 ✓/×；指着手写的字或写在空白本子上的，只画成一条短批注）。批改符号（都画在 anchor/box 那块上，只标要紧的）：tick 对 ✓（用户问对不对、或关键的一步才打）；cross 错 ✗（text 写一句为什么）；strike 删除线，该删的（text 写改成什么或为什么删）；insert 插入符 ^，该补的（text 写补的字）；wavy 波浪线表示存疑（text 写一句疑问）；highlight 荧光笔，标关键的；brace 大括号把几行括起来，要合并或归纳时用（text 写一句）；number 圈着的编号，给步骤排顺序（text 写 1、2、3）；cross、strike、wavy 不带 text 的那一条会被退回、不画（工具结果里写明第几条缺什么，同一次的别的照写）。概念图（用户把框、圈着的词用箭头连起来）上的四种都是建议，画成虚线，用户点 ✓/×，采纳的变实线：label 给用户画的箭头补关系词（anchor 填那条箭头，text 两三个字），node 建议加一个概念（text 是概念，anchor 填放在哪个旁边，links 列出要连的组），link 建议加一条线（from、to 填组号，text 是关系词），group 建议把几个归成一类（anchors 列出那几组，text 是类名）；概念图里连错的线用 cross 标在那条线上，有疑问用 question，中心概念用 circle。sketch 一张手绘风格的示意图或方框图（方框图、流程、因果关系）：只给结构（nodes 节点、edges 连线、groups 分组），不写坐标，草稿纸排版；text 可写一句图注；草稿纸把它放在 anchor/box 所指内容旁边不压字的地方（空白本子里先看右边再看下面，文档页、推送页上在下面），anchor 写 end 或不写就接在页面内容后面。figure 一张你在电脑上生成的图（数据图、函数曲线这类要准确的，matplotlib 等画成 PNG 或 SVG）：path 填文件路径，text 写一句图注，放法和 sketch 一样。formula 一个排版好的公式（tex 写 LaTeX，不带 $），放法和 sketch 一样，平板上排成数学公式。result 回报一条采纳的修改改完了没有（在 ink_edit → 改文件 → ink_import 之后）：anchor 填 s 编号，ok 填 true / false，没改成时 text 写一句原因；没回报的，之后的消息里会列出来",
                        "codex": "write 长的回答（空白本子里不太长、旁边有空时摊在纸上，否则平板在 anchor 那处标一个圈号，用户点开看全文；place 说想放哪，fold 收着）；note 短批注（约 40 字以内，写长了收成圈号卡片；用细线连到 anchor 指的笔迹，位置草稿纸自己找）；question 以问句写的短批注；underline 下划线；circle 圈出；arrow 箭头（from、to，连起两处）；read 你对一组手写的读法（anchor 填组号，照原样转写；用户在平板上打开「AI 读到了什么」时显示在那几笔下面）；suggest 要用户同意才动的一处修改，只用在文档页、推送页上印刷的内容（框住 anchor/box 那块，text 写改成什么，用户点 ✓/×；指着手写的字或写在空白本子上的，只画成一条短批注）。批改符号（都画在 anchor/box 那块上，只标要紧的）：tick 对 ✓（用户问对不对、或关键的一步才打）；cross 错 ✗（text 写一句为什么）；strike 删除线，该删的（text 写改成什么或为什么删）；insert 插入符 ^，该补的（text 写补的字）；wavy 波浪线表示存疑（text 写一句疑问）；highlight 荧光笔，标关键的；brace 大括号把几行括起来，要合并或归纳时用（text 写一句）；number 圈着的编号，给步骤排顺序（text 写 1、2、3）；cross、strike、wavy 不带 text 的那一条会被退回、不画（工具结果里写明第几条缺什么，同一次的别的照写）。概念图（用户把框、圈着的词用箭头连起来）上的四种都是建议，画成虚线，用户点 ✓/×，采纳的变实线：label 给用户画的箭头补关系词（anchor 填那条箭头，text 两三个字），node 建议加一个概念（text 是概念，anchor 填放在哪个旁边，links 列出要连的组），link 建议加一条线（from、to 填组号，text 是关系词），group 建议把几个归成一类（anchors 列出那几组，text 是类名）；概念图里连错的线用 cross 标在那条线上，有疑问用 question，中心概念用 circle。sketch 一张手绘风格的示意图或方框图（方框图、流程、因果关系）：只给结构（nodes 节点、edges 连线、groups 分组），不写坐标，草稿纸排版；text 可写一句图注；草稿纸把它放在 anchor/box 所指内容旁边不压字的地方（空白本子里先看右边再看下面，文档页、推送页上在下面），anchor 写 end 或不写就接在页面内容后面。figure 一张你在电脑上生成的图（数据图、函数曲线这类要准确的，matplotlib 等画成 PNG 或 SVG）：path 填文件路径，text 写一句图注，放法和 sketch 一样。formula 一个排版好的公式（tex 写 LaTeX，不带 $），放法和 sketch 一样，平板上排成数学公式。result 回报一条采纳的修改改完了没有（在 ink_edit → 改文件 → ink_import 之后）：anchor 填 s 编号，ok 填 true / false，没改成时 text 写一句原因；没回报的，之后的消息里会列出来"
                      }
                    }
                  }
                }
              },
              "text": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "write/note/question/read 的文字；suggest 写改成什么（如「改为：……」「删去这句」，最多 120 字）；批改符号旁边的一句话（不超过 40 字），insert 是补的字、number 是编号；arrow 可带不超过 8 字的标签"
                  }
                }
              },
              "q": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "write 回答红笔问题时：那个问题的原文（照用户写的转写），显示在点开的卡片顶上，用户擦掉红字后也看得到；带 card 时填你读到的卡片上的那句红字，显示在接上的那一段前面"
                  }
                }
              },
              "card": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "write 回应用户在长回答卡片（或以前由短批注收成的卡片）上写的红字时：那张卡片的圈号 n（消息里写着「圈号 n 的卡片」）。带了它，这段 text 接在那张卡片最下面，不出新的圈号"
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
                    "claude,codex": "write：想把这段话摊在纸上的哪里——所答内容的 right（右边）、below（下面）、left（左边）、above（上面），或消息里那一页的图里的一个像素框 [x0,y0,x1,y1]；草稿纸先试那里，放不下（会压到用户的字或别的蓝字、出纸）再照常找，都放不下就收成圈号。不写由草稿纸定"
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
                    "claude,codex": "write：true 表示这条收着——只标圈号，用户点开看，不摊在纸上"
                  }
                }
              },
              "anchor": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "笔迹编号如 g3；一组分了几行（消息里写着「分 N 行」）时 g3:1 指它的第 1 行。read 填读的那一组（或那一行）；write 填所答的那条红笔（或它讲的那处笔迹）：圈号标在它右边，不要写 end；sketch、figure、formula 可写 end 表示接在页面内容后面"
                  }
                }
              },
              "from": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "arrow/link 的起点编号"
                  }
                }
              },
              "to": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "arrow/link 的终点编号"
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
                    "claude,codex": "group：归成一类的那几组的编号"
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
                    "claude,codex": "node：新概念要连过去的组的编号"
                  }
                }
              },
              "ok": {
                "type": "boolean",
                "description": {
                  "@host": {
                    "claude,codex": "result：改成了 true，没改成 false"
                  }
                }
              },
              "tex": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "formula 的 LaTeX（不带 $），如 \\frac{a+b}{2}"
                  }
                }
              },
              "nodes": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "sketch 的节点：每个是一个字符串（就是节点的字），或 {id, text, shape}；字要短（不超过 12 个字），shape 填 round 画成椭圆，默认方框。最多 24 个"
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
                    "claude,codex": "sketch 的连线（带箭头）：from、to 填节点的 id 或字，text 写两三个字的关系词，dash 为 true 画虚线。最多 40 条"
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
                    "claude,codex": "sketch 的分组：nodes 列出组里的节点，text 是组名，画成虚线框"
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
                    "claude,codex": "sketch：从左往右（LR）还是从上往下（TB）排；不写时四层以内从左往右"
                  }
                }
              },
              "path": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "figure：图的文件路径（PNG、JPG、SVG；相对路径按当前项目目录）"
                  }
                }
              },
              "w": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "sketch 旧写法：坐标范围的宽，默认 600"
                  }
                }
              },
              "h": {
                "type": "number",
                "description": {
                  "@host": {
                    "claude,codex": "sketch 旧写法：坐标范围的高，默认 300"
                  }
                }
              },
              "shapes": {
                "type": "array",
                "description": {
                  "@host": {
                    "claude,codex": "sketch 旧写法（尽量用 nodes/edges/groups）：形状，坐标都在 w × h 里：line（pts 折线，arrow 画箭头，dash 虚线，text 写在中段旁）、curve（pts，过这些点的平滑曲线）、rect（x、y、w、h，text 写在框中间）、ellipse（cx、cy、rx、ry，text）、text（x、y 是这行字的左端、竖直居中，size 字号默认 20）、axes（x、y、w、h 坐标轴，左下角为原点，xlabel、ylabel）",
                    "agy": "旧式 sketch 的图形，结构图优先用 nodes 和 edges。"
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
                    "claude,codex": "消息里那一页的图里的像素框 [x0,y0,x1,y1]"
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
        "claude": "把一个文件推到用户平板的草稿纸上，成为一页，让用户在上面手写、圈画后发回来：推的页进你这个对话所在项目文件夹自己的那本（默认叫「推送 · 文件夹名」，没有就新开一本），用户在这一页上写的发回给你。支持图片（png/jpg）、PDF 和 Word、PPT（用 page 选页）、SVG，以及文本/代码文件（排成一页，page 表示第几个 70 行）。整份文档要让用户翻着写，用 ink_import。",
        "codex": "把一个文件推到用户平板的草稿纸上，成为一页，让用户在上面手写、圈画后发回来：推的页进你这个对话所在项目文件夹自己的那本（默认叫「推送 · 文件夹名」，没有就新开一本），用户在这一页上点「AI」交回来的发回给你（用 ink_wait 收）。支持图片（png/jpg）、PDF 和 Word、PPT（用 page 选页）、SVG，以及文本/代码文件（排成一页，page 表示第几个 70 行）。整份文档要让用户翻着写，用 ink_import。",
        "agy": "把一个文件推到平板草稿纸上成为一页，让用户在上面手写、圈画后发回本对话。支持图片（png/jpg/svg）、PDF、Word、PPT（用 page 选页）以及文本/代码文件（page 表示第几段 70 行）。相对路径按本对话的项目目录解析。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": "文件路径（相对路径按当前项目目录解析）"
        },
        "page": {
          "type": "number",
          "description": {
            "@host": {
              "claude,codex": "PDF、Word、PPT 的页码（从 1 起），或文本文件的第几段 70 行",
              "agy": "PDF/Word/PPT 页码（从 1 起），或文本文件的第几段 70 行"
            }
          }
        },
        "title": {
          "type": "string",
          "description": "在平板上显示的标题"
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
        "claude": "取用户平板草稿纸当前这一页的快照（这一页的图、字帖、书写过程），用于用户在对话里提到「看我草稿纸上写的」之类的时候。返回图片路径，之后用 Read 查看。需要平板上开着草稿纸页面。",
        "codex": "取用户平板草稿纸当前这一页的快照（这一页的图、字帖、书写过程），用于用户在对话里提到「看我草稿纸上写的」之类的时候。图附在结果里，也写着路径。需要平板上开着草稿纸页面。",
        "agy": "抓取平板草稿纸当前打开那一页的快照（图片路径与书写过程），返回后用 read_file 查看。需要平板当前开着草稿纸页面。"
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
        "claude,codex": "把一整份文档导入用户平板的草稿纸，成为一个可以翻页、手写的本子：PDF、PPT/PPTX、Word（DOC/DOCX，用本机 Office 转换）、EPUB、图片、Markdown 和纯文本。同一个文件再导入，会原地更新原来那本：页按内容对齐，用户的手写跟着对应的页走，平板上能对比新旧版、看到改动处。改已导入的文档：动手前先调 ink_edit（它问用户覆盖还是另存，并先备份），按它返回的路径改完，再用这个工具导入改好的那个文件：覆盖的导入原文件；另存的导入 ink_edit 新建的那个文件，平板上那本自动换成它（不用 replace）。然后用 ink_reply 的 result 回报采纳的修改建议改成了没有。用户在对话里打字让你改已导入的文档也一样。不经 ink_edit 另存成新文件名的新版本（如 v47 → v48）用 replace 指定替换哪本。只想推某一页让用户圈画时用 ink_show。",
        "agy": "把一整份文档导入平板草稿纸成为可翻页手写的本子（PDF/PPTX/DOCX/EPUB/图片/Markdown/纯文本）。同一个文件再次导入会原地更新并保留手写；修改已导入文档前请先调 ink_edit。相对路径按本对话的项目目录解析。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": "文件路径（相对路径按当前项目目录解析）"
        },
        "title": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "在平板上显示的名字，默认用文件名",
              "agy": "在平板上显示的本子名，默认用文件名"
            }
          }
        },
        "replace": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "用这个文件替换草稿纸里已有的哪本（本子名字），笔迹保留、可对比新旧版",
              "agy": "替换草稿纸里已有的哪一本（本子名）"
            }
          }
        },
        "as_new": {
          "type": "boolean",
          "description": "即使导入过，也另建一本"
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
        "claude": "检测用户草稿纸上一整本的内容：把一本里写过字的每一页（文档页/推送页连同用户的手写、你之前的批注）在电脑上画成图，返回各页图片路径和书写过程，之后用 Read 逐页看。用户说「我在好几页上写了」「看看整本」或想知道用户在哪些页留了意见时用。不需要平板开着。",
        "codex": "检测用户草稿纸上一整本的内容：把一本里写过字的每一页（文档页/推送页连同用户的手写、你之前的批注）在电脑上画成图，返回各页的书写过程和图的路径，各页的图也附在结果里（页太多、图太大时只附前面几张，其余的结果里写明）。用户说「我在好几页上写了」「看看整本」或想知道用户在哪些页留了意见时用。不需要平板开着。",
        "agy": "检测草稿纸上一整本里写过字的每一页，渲染成图并返回各页路径与书写过程，之后用 read_file 逐页查看。不需要平板当前打开。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "nb": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "本子：名字（如 PPT 文件名、推送的页所在的「推送 · 文件夹名」）或 id（scratch=草稿本，book:文件名.pdf）；省略则为平板当前打开的本子",
              "agy": "本子名或 id（scratch / book:...），省略则检测当前本子"
            }
          }
        },
        "pages": {
          "type": "array",
          "items": {
            "type": "number"
          },
          "description": "只看这些页（从 1 起）；省略则为所有写过字的页"
        },
        "only_new": {
          "type": "boolean",
          "description": "只要上次看过之后有新笔迹的页"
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
              "claude,codex": "配合单独一页：只截页面坐标 y0–y1 这一段并放大",
              "agy": "配合单独一页：只截页面坐标 [y0, y1] 这一段并放大"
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
        "claude": "图里本身读不准、且关系到意思的字迹要问；图里清晰可辨时直接以图为准。只有这次还要回答的红笔问题、要代进计算的数字和符号、要据此改文件的内容，若你的读法与消息里电脑识别在实词、数字或符号上明显不同，别凭上下文猜。用 mcp__inkpad__ink_confirm 一轮合问一次，最多三处，拿到回答再答。仅标点、语气词不同不问；其余草稿和背景照图读，拿不准就说明假设。平板卡片附截图、你的读法和候选，用户可点选或手写更正。等用户回答最多约 45 秒，之后的回答作为新消息送来。",
        "codex": "图里清晰可辨时直接以图为准。只有图里本身读不准、又关系到意思的字迹（字、符号、下标、数字），才在平板上弹确认卡片：附那一块的截图、你的读法和候选，用户点选或手写更正。会等用户回答（最多约 45 秒），返回用户的读法。还没答时，照结果说的收之后的回答。一次可问几处。",
        "agy": "图里清晰可辨时直接以图为准。只有图里本身读不准、又关系到意思的字迹（字、符号、下标、数字），才在平板上弹确认卡片（附截图与候选）。平板在线时最多等约 45 秒；超时或平板离线时卡片留在平板上，后续回答会作为新消息自动送来。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "submission": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "【草稿纸】消息里的 submission 编号；省略则为平板当前那一页",
              "agy": "【草稿纸】消息里的 submission 编号"
            }
          }
        },
        "page": {
          "type": "number",
          "description": "整本检测消息里的页码（从 1 起）"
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
                    "claude,codex": "笔迹编号，如 g3",
                    "agy": "笔迹组号，如 g3"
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
                    "claude,codex": "没有编号时：图里的像素框 [x0,y0,x1,y1]",
                    "agy": "无编号时：像素框 [x0, y0, x1, y1]"
                  }
                }
              },
              "guess": {
                "type": "string",
                "description": "你的读法"
              },
              "options": {
                "type": "array",
                "items": {
                  "type": "string"
                },
                "description": {
                  "@host": {
                    "claude": "其他候选读法，可省略。给了组号，卡片会用该组的电脑读法补足候选。",
                    "codex,agy": "其他候选读法"
                  }
                }
              },
              "question": {
                "type": "string",
                "description": {
                  "@host": {
                    "claude,codex": "想问的话，如「这里是 ρ 还是 p？」",
                    "agy": "想问的话"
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
        "claude": "在用户平板的草稿纸顶上发一张问话卡片。能写在纸上的都写在纸上（用 ink_reply），只有两种情况才用它：要用户回答才能继续的问题（question，可带 0–4 个短选项；用户点一个，或用笔在卡片上手写），和纸上放不下的结果（result）。别的对话内容不发到平板。问题卡片会等用户回答约一分半：点了选项，返回那个选项的原文；手写的，返回一张图的路径，用 Read 看图读出用户写的。一分半还没答，就停在这里等着，不要替用户选；卡片留在平板上，用户答了，答案会作为一条新消息（【草稿纸·回答】）送来。用户也可能点「忽略」不答：返回会告诉你，忽略了的问题不要再问。结果卡片发出去就返回，用户看完点「知道了」它就消失，不用等。平板没打开草稿纸时卡片不发，马上告诉你：改在对话里问、在对话里说。",
        "codex": "在用户平板的草稿纸顶上发一张问话卡片。能写在纸上的都写在纸上（用 ink_reply），只有两种情况才用它：要用户回答才能继续的问题（question，可带 0–4 个短选项；用户点一个，或用笔在卡片上手写），和纸上放不下的结果（result）。别的对话内容不发到平板。问题卡片会等用户回答约一分半：点了选项，返回那个选项的原文；手写的，返回那张图（附在结果里，也写着路径），看图读出用户写的。一分半还没答，卡片留在平板上。不要替用户选，照结果说的收之后的回答。用户也可能点「忽略」不答：返回会告诉你，忽略了的问题不要再问。结果卡片发出去就返回，用户看完点「知道了」它就消失，不用等。平板没打开草稿纸时卡片不发，马上告诉你：改在对话里问、在对话里说。",
        "agy": "在平板草稿纸顶栏发一张问话卡片（question，0–4 个短选项/可手写）或结果卡片（result，纸上放不下的结果）。question 和 result 只给一个。平板离线时不发卡片、立刻返回提示改在对话里沟通。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "question": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "要用户回答的一句话（问题卡片）；和 result 只给一个",
              "agy": "要用户回答的一句话（与 result 二选一）"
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
              "claude,codex": "0–4 个短选项（几个字），用户点一个；不给就只能手写回答",
              "agy": "0–4 个短选项"
            }
          }
        },
        "handwrite": {
          "type": "boolean",
          "description": {
            "@host": {
              "claude,codex": "能不能用笔在卡片上手写回答，默认能；只许点选项时填 false（这时要给 options）",
              "agy": "是否允许手写回答，默认 true"
            }
          }
        },
        "result": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "纸上放不下的结果（结果卡片，可多段，用 \\n 换行）；和 question 只给一个",
              "agy": "纸上放不下的结果卡片内容（与 question 二选一）"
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
        "claude": "改用户电脑上一份已导入草稿纸的文档之前先调它（用户交上来的文档页对应的原文件，或用户在对话里点名的）：每一轮动手改之前调一次；一次只办一个文件，这一轮要改同一个文件的几处合起来只调一次，要改两个文件就调两次，下一轮再改再调。不带 mode：在用户平板顶上问「覆盖原文件，还是另存一份？」，等用户点选约一分半。用户还没选，就停在这里等着，不要替用户选，也不要先动这个文件；用户选了，会作为一条新消息送来，到时带上 mode 再调一次。用户点了「忽略」，这次就不改这个文件。平板没打开草稿纸时马上告诉你：在对话里问用户，再带上 mode 调。带 mode 就不弹卡片，直接办：overwrite 先备份原文件，然后你改原文件本身；saveas 在原文件旁边另存一份（如 v47 → v48），返回新文件的路径，你改这个新文件，原文件不要动。有了备份，用户在平板上能撤回。按返回的路径改完：用 ink_import 导入改好的那个文件（平板上那本原地换成新版；另存的，那本换成新文件），采纳的修改建议再用 ink_reply 的 result 逐条回报改成了没有。用户在对话里打字让你改已导入的文档也一样先调它：用户已经说了覆盖还是另存，就带上 mode；没说的，在对话里问用户。备份在草稿纸数据文件夹（消息里图片所在 submissions 的上一层）的 keep 里：用户要找回旧版或第一次改之前的原件时去那里拿；拿回来要盖掉现在这份时，也算改文件，照样先调它，再拿备份的内容覆盖。",
        "codex": "改用户电脑上一份已导入草稿纸的文档之前先调它（用户交上来的文档页对应的原文件，或用户在对话里点名的）：每一轮动手改之前调一次；一次只办一个文件，这一轮要改同一个文件的几处合起来只调一次，要改两个文件就调两次，下一轮再改再调。不带 mode：在用户平板顶上问「覆盖原文件，还是另存一份？」，等用户点选约一分半。用户还没选就先别动这个文件。照结果说的收之后的选择，到时带上 mode 再调一次。用户点了「忽略」，这次就不改这个文件。平板没打开草稿纸时马上告诉你：在对话里问用户，再带上 mode 调。带 mode 就不弹卡片，直接办：overwrite 先备份原文件，然后你改原文件本身；saveas 在原文件旁边另存一份（如 v47 → v48），返回新文件的路径，你改这个新文件，原文件不要动。有了备份，用户在平板上能撤回。按返回的路径改完：用 ink_import 导入改好的那个文件（平板上那本原地换成新版；另存的，那本换成新文件），采纳的修改建议再用 ink_reply 的 result 逐条回报改成了没有。用户在对话里打字让你改已导入的文档也一样先调它：用户已经说了覆盖还是另存，就带上 mode；没说的，在对话里问用户。备份在草稿纸数据文件夹（消息里图片所在 submissions 的上一层）的 keep 里：用户要找回旧版或第一次改之前的原件时去那里拿；拿回来要盖掉现在这份时，也算改文件，照样先调它，再拿备份的内容覆盖。",
        "agy": "改电脑上已导入草稿纸的原文档之前先调它。不带 mode 时在平板顶栏问「覆盖原文件，还是另存一份？」并最多等约 90 秒；带 mode（overwrite / saveas）则直接备份或另存并返回应修改的文件路径。"
      }
    },
    "inputSchema": {
      "type": "object",
      "properties": {
        "path": {
          "type": "string",
          "description": {
            "@host": {
              "claude,codex": "要改的那个原文件的路径（相对路径按当前项目目录解析）",
              "agy": "要改的原文件路径（相对路径按当前项目目录解析）"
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
              "claude,codex": "用户已经说了时填：overwrite 覆盖原文件（先备份），saveas 另存一份（改新文件）。不填就在平板上问用户",
              "agy": "用户已明确选择时填 overwrite 或 saveas；未明确时不填"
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
