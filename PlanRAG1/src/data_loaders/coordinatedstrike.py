# data_loaders/coordinatedstrike.py
from .db_schema import GDB_INFO, RDB_INFO

def cs_dataloader(question_num, question_path):
    import json
    with open(question_path, 'r', encoding='utf-8') as f:
        questions = json.load(f)
    
    # 逻辑同上
    data = questions[int(question_num) - 1] 
    
    question = data.get("question", "")
    golden_answer = data.get("answer", "Unknown")
    
    # 返回：问题、标准答案、场景标识
    return question, golden_answer, "CoordinatedStrike"