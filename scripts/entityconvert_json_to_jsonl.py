import json


input_file = "/home/zhangyuan/mywork/projects/semantic-graph-query/data/input/neo4j_query_table_data_2026-8-3.json"
output_file = "/home/zhangyuan/mywork/projects/semantic-graph-query/data/input/entity_dict.jsonl"


def convert():

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)


    with open(output_file, "w", encoding="utf-8") as f:

        for item in data:

            obj = {
                "text": item.get("name"),
                "canonical_name": item.get("name"),
                "entity_id": item.get("entity_id"),
                "is_alias": False,
                "entity_type": item.get("entity_type"),
                "label": None,
                "definition": item.get("definition")
            }


            # labels数组转成单个label
            labels = item.get("labels")

            if labels and len(labels) > 0:
                obj["label"] = labels[0]


            # 一行一个json
            f.write(
                json.dumps(
                    obj,
                    ensure_ascii=False
                )
                + "\n"
            )


if __name__ == "__main__":
    convert()