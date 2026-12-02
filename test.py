from datetime import datetime

now = datetime.now().strftime("%A")

print(now)

title = "BHEEMU\nsomu"

name_Dict = {
    "name":"bheemu",
    "age":17,
    "class":"inter"
}

print(name_Dict.get("name","age"))

