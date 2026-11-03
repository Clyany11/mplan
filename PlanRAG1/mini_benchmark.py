# 创建测试脚本

# !/usr/bin/env python3
import subprocess
import json
import time
import csv
import os
from datetime import datetime


def load_ground_truth(scenario):
    """加载标准答案"""
    if scenario == "building":
        file_path = "data/building/questions/simulated_questions.json"
    else:  # locating
        file_path = "data/locating/questions/simulated_questions.json"

    with open(file_path, 'r') as f:
        data = json.load(f)

    # 创建问题编号到答案的映射
    truth_map = {}
    for item in data:
        q_num = item.get('question_num')
        if q_num:
            truth_map[q_num] = item.get('answer')
    return truth_map


def run_single_test(technique, scenario, database, question_num, model):
    """运行单个测试并返回结果"""
    cmd = [
        "python", "src/main.py",
        "--technique", technique,
        "--scenario", scenario,
        "--database", database,
        "--question_num", str(question_num),
        "--model", model
    ]

    print(f"运行: {technique} - {scenario} - {database} - 问题{question_num}")

    try:
        start_time = time.time()
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        end_time = time.time()
        duration = end_time - start_time

        output = result.stdout + result.stderr

        # 提取最终答案
        final_answer = None
        for line in output.split('\n'):
            if "Final answer:" in line:
                final_answer = line.split("Final answer:")[1].strip()
                # 清理答案格式
                final_answer = final_answer.replace('"', '').replace("'", "").strip()
                break

        return {
            'success': True,
            'output': output,
            'final_answer': final_answer,
            'duration': duration,
            'error': None
        }

    except subprocess.TimeoutExpired:
        return {
            'success': False,
            'output': '',
            'final_answer': None,
            'duration': 300,
            'error': 'Timeout'
        }
    except Exception as e:
        return {
            'success': False,
            'output': '',
            'final_answer': None,
            'duration': 0,
            'error': str(e)
        }


def main():
    # 测试配置
    TECHNIQUES = ["SingleRAG", "IterRAG", "PlanRAG"]
    SCENARIOS = ["building", "locating"]
    DATABASES = ["relational", "graph"]
    MODEL = "deepseek-chat"

    # 每个组合测试的问题编号（避免问题1，从2开始）
    TEST_QUESTIONS = {
        "building": [2, 55, 100],  # 5个问题
        "locating": [2, 55,100]  # 5个问题
    }

    # 加载标准答案
    print("加载标准答案...")
    ground_truth = {
        "building": load_ground_truth("building"),
        "locating": load_ground_truth("locating")
    }

    # 创建结果文件
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    results_file = f"mini_benchmark_results_{timestamp}.csv"

    with open(results_file, 'w', newline='', encoding='utf-8') as csvfile:
        fieldnames = ['technique', 'scenario', 'database', 'question_num',
                      'predicted_answer', 'ground_truth', 'is_correct',
                      'duration', 'success', 'error']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()

        total_tests = 0
        successful_tests = 0

        # 运行所有测试组合
        for technique in TECHNIQUES:
            for scenario in SCENARIOS:
                for database in DATABASES:
                    for question_num in TEST_QUESTIONS[scenario]:
                        total_tests += 1

                        # 获取标准答案
                        truth = ground_truth[scenario].get(question_num)
                        if truth is None:
                            print(f"⚠️ 警告: 问题{question_num}没有标准答案，跳过")
                            continue

                        # 运行测试
                        result = run_single_test(technique, scenario, database, question_num, MODEL)

                        # 判断正确性
                        is_correct = False
                        if result['success'] and result['final_answer']:
                            # 简单匹配：答案完全一致
                            is_correct = (str(result['final_answer']).lower() == str(truth).lower())
                            if is_correct:
                                successful_tests += 1

                        # 记录结果
                        writer.writerow({
                            'technique': technique,
                            'scenario': scenario,
                            'database': database,
                            'question_num': question_num,
                            'predicted_answer': result['final_answer'] or 'None',
                            'ground_truth': truth,
                            'is_correct': is_correct,
                            'duration': round(result['duration'], 2),
                            'success': result['success'],
                            'error': result['error'] or 'None'
                        })

                        # 实时输出进度
                        status = "✅" if is_correct else "❌"
                        print(
                            f"{status} 结果: 预测={result['final_answer']}, 标准={truth}, 正确={is_correct}, 耗时={result['duration']:.1f}s")

                        # 避免API限制，添加延迟
                        print("等待3秒...")
                        time.sleep(3)

        # 统计结果
        accuracy = (successful_tests / total_tests) * 100 if total_tests > 0 else 0

        print(f"\n🎯 测试完成!")
        print(f"总测试数: {total_tests}")
        print(f"成功测试: {successful_tests}")
        print(f"准确率: {accuracy:.1f}%")
        print(f"结果文件: {results_file}")


if __name__ == "__main__":
    main()
