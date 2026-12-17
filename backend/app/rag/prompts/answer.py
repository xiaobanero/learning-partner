COMMON_NOTICE = '以上内容来自模型通用知识，请自行核实'


def prefix(mode, question):
    if mode == 'kb':
        return f'根据关键字{question}, 检索到如下内容: '
    branch = '联网查询结果' if mode == 'web' else '自我常识补充'
    return f'在知识库中没有找到关于{question}的相关内容, 以下是{branch}: '
