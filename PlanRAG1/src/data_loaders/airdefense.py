# data_loaders/airdefense.py
from .db_schema import GDB_INFO, RDB_INFO  # 引用你写好的那个大字符串

def ad_dataloader(question_num, question_path):
    import json
    with open(question_path, 'r', encoding='utf-8') as f:
        questions = json.load(f)
    
    # 逻辑：根据编号获取题目
    # 注意：如果 question_num 是从 1 开始的，这里可能需要减 1
    data = questions[int(question_num) - 1] 
    
    question = data.get("question", "")
    golden_answer = data.get("answer", "Unknown")
    
    # 返回：问题、标准答案、场景标识
    return question, golden_answer, "AirDefense"