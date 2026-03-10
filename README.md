# MrSiderDoc: 在线文档爬取工具
## Features
1. 只要文档页面有侧边栏目录，就可以一键爬取
2. 保持文档的层级关系
3. 自动转换成markdown格式
非常适合需要本地LLM读在线文档的情景！

## Usage
以牢贵的rcore文档为例

### 0x01 启动脚本
```shell
python doc_sidebar_tool.py
```

### 0x02 粘贴基准url
并不需要是doc的最顶层目录，只要保证和下面的xpath是在同一个页面获得的即可.

![](/screenshot/base_url.png)

```
(venv14) woc@myarch:repo/MrSiderDoc $ python doc_sidebar_tool.py 
Base site address: https://learningos.cn/rCore-Tutorial-Guide/chapter2/0intro.html
```

### 0x03 找到侧边栏的xpath
右键随便选择一个sidebar的元素进行inspect, 然后往上层寻找一个element，使其能够包裹所有的sidebar item. 接着`右键->Copy->Copy xpath`

![](/screenshot/xpath.png)

```
(venv14) woc@myarch:repo/MrSiderDoc $ python doc_sidebar_tool.py 
Base site address: https://learningos.cn/rCore-Tutorial-Guide/chapter2/0intro.html
Sidebar XPath: /html/body/div[1]/aside/div/div/div[2]
```

### 0x04 选择输出目录
```
(venv14) woc@myarch:repo/MrSiderDoc $ python doc_sidebar_tool.py 
Base site address: https://learningos.cn/rCore-Tutorial-Guide/chapter2/0intro.html
Sidebar XPath: /html/body/div[1]/aside/div/div/div[2]
Target directory: rcore
```
接着查看output dir, 有html和markdown两个目录，你应该会想用markdown格式的.
```
(venv14) woc@myarch:repo/MrSiderDoc $ ls -l rcore
total 20
drwxr-xr-x 1 woc woc  1026 Mar 10 10:47 html
-rw-r--r-- 1 woc woc 18089 Mar 10 10:47 manifest.json
drwxr-xr-x 1 woc woc   998 Mar 10 10:47 markdown
```
![](/screenshot/output.png)

## Warnning
目前没有爬取图片的功能