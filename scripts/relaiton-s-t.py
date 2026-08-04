import json


input_file = "/home/zhangyuan/mywork/projects/semantic-graph-query/data/input/relation_definitions.json"
output_file = "/home/zhangyuan/mywork/projects/semantic-graph-query/data/input/relation_definitions.json"


def swap_source_target():

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)


    # 如果你的最外层是 {"relations": [...]}
    relations = data["relations"]


    new_relations = []

    for item in relations:

        new_item = {
            "canonical_relation": item.get("canonical_relation"),

            # 交换
            "source_labels": item.get("source_labels", []),
            "target_labels": item.get("target_labels", []),

            # 保留
            "aliases": item.get("aliases", []),
            "description": item.get("description", "")
        }

        new_relations.append(new_item)


    result = {
        "relations": new_relations
    }


    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(
            result,
            f,
            ensure_ascii=False,
            indent=2
        )


if __name__ == "__main__":
    swap_source_target()