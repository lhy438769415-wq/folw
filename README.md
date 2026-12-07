# Folw · 业务流程工作台

Windows 免安装桌面应用。上传业务框架，起草流程，检查修改，从同一项目导出键盘图、流程图清单和可编辑的 Draw.io。

## 使用

1. 将发布包解压到有写权限的目录，双击 `Folw.exe`。整个文件夹包含运行所需组件。电脑需有 Windows x64 和 Microsoft Edge WebView2 Runtime。
2. 导入现有键盘图或带业务名称、流程组的流程清单。一个文件包含多项业务时，选中本次业务。也可选用已配置的运营参考，或用空白模板填写业务名称、所属阶段、工作模块。程序沿用原编号，缺号时在内部生成。
3. 点击「生成草稿」。默认逐个工作模块起草并保存，可选单个模块。再次起草时保留已有同名流程。资料不足时可集中补充。
4. 点图上节点修改。涉及一段流程或多图时，用「按描述修改」，选择范围并查看原图、改后图与变更清单，确认后应用。
5. 从「导出成果」下载单项文件或整套 ZIP。「项目」菜单可查看版本评审。提交、退回、对比与发布在本地项目内操作。

每个 L3 默认画成一张图。有两个以上独立段落，且能串联并交接实际产出时，生成服务可生成 L4 子图。整套 ZIP 含两份 Excel 和按业务目录整理的 Draw.io 文件。

## 数字化部门配置

首次启动后，程序旁边会有 `工作台数据`。试点可通过环境变量 `WORKFLOW_DATA_DIR` 指向已有目录。升级时保留数据目录并替换发布包内的程序文件。已保存的项目、草稿、资料和版本随数据目录保留。

- `工作台数据/model.json` 配置公司认可的生成服务。接口使用聊天请求格式，接收 `model` 和 `messages`，返回 `choices[0].message.content`。环境变量 `WORKFLOW_MODEL_KEY` 可提供密钥。也支持使用 `WORKFLOW_MODEL_URL`、`WORKFLOW_MODEL` 配置。服务使用 HTTPS 或本机地址。
- `工作台数据/company/profile.json` 管理组织、适用口径和制度目录。PDF 路径相对于配置文件，也可填写绝对路径。工作台按章节、附件和页码定位带书签 PDF，无书签 PDF 按页查找。扫描件可先转文字。
- `工作台数据/company/catalogs.xlsx` 可放一份已确认的运营目录参考。每张表对应一项业务，可用空白模板的表格方式，也可用原有键盘图。参考目录通过公司内部配发。
- 公司制度、生成密钥、项目数据由数字化部门在内部配发。可以用「项目 → 打开示例」检查改图和导出。真实资料起草使用已配置的生成服务。

配置示例中的地址和名称需换成试点实际配置。

```json
{"url":"https://model.example.com/v1/chat/completions","model":"your-model"}
```

```json
{
  "name":"示例公司",
  "version":"试点组织口径",
  "roles":[{"subject":"公司","level":"总部","name":"财务部","aliases":["总部财务"]}],
  "rules":[{"name":"决策权限","guidance":"按事项核对发起、审核和决策主体。","reference":"《授权手册》第2章"}],
  "documents":[{"level":"公司 · 权责","file":"制度/授权手册.pdf"}]
}
```

## 构建和验证

使用 Windows x64、Python 3.13。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\build-desktop.ps1 -Python .\.venv\Scripts\python.exe
```

发布时压缩整个 `dist/Folw` 文件夹。日常迭代由代码仓库维护，发布包可从内部分发渠道升级。开发时也可运行 `python app.py` 在本机浏览器查看同一界面。
