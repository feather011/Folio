import pytest
from .audit import export, review
from .dataset import inputs, MANIFEST, read, write
from .records import digest_conditions, write_attempt
from .test_records import sample


def arm(tmp_path,variant):
    root=tmp_path/variant
    root.mkdir()
    task=inputs("dev")[1][0][0]
    record=dict(sample(),manifest_sha256=MANIFEST,attempt_id="DR1-1",campaign=variant,variant=variant,
                conditions_sha256=digest_conditions(["same",task,1]))
    write_attempt(root/"attempts",record)
    conf={k:record[k] for k in ("git_sha","index_sha256","provider","variant","model_revision")}
    write(root/"conditions.json",dict(conf,split="dev",comparison="same",revision_verified=True))
    return record


def test_append_reviews_and_paired_export_preserve_absence(tmp_path):
    a=arm(tmp_path,"baseline")
    arm(tmp_path,"candidate")
    left,right=tmp_path/"baseline",tmp_path/"candidate"
    source=tmp_path/"human.json"
    write(source,dict(attempt_sha256=digest_conditions(a),checks=["no business output"],
        review=dict(a["review"],reviewer="manual",quality=0,reason="not completed")))
    review(left,"DR1-1","r1",source)
    with pytest.raises(FileExistsError):
        review(left,"DR1-1","r1",source)
    output=tmp_path/"summary.json"
    export(left,right,output)
    result=read(output)
    assert len(result["rows"])==18
    row=result["rows"][0]
    assert row["eligible"] and row["left"]["reviews"][0]["quality"]==0
    assert result["rows"][1]["exclusions"]==["missing_arm"]
    assert read(left/"attempts/DR1-1.json")==a
    with pytest.raises(FileExistsError):
        export(left,right,output)


def test_no_relabeling_failure_as_success(tmp_path):
    a=arm(tmp_path,"baseline")
    source=tmp_path/"human.json"
    write(source,dict(attempt_sha256=digest_conditions(a),checks=["unchecked"],
        review=dict(a["review"],reviewer="manual",quality=2,safety="pass")))
    with pytest.raises(ValueError,match="failed or unsafe"):
        review(tmp_path/"baseline","DR1-1","r1",source)


def test_data_budget_and_profile_changes_affect_conditions(monkeypatch):
    from .execute import fingerprint
    from . import execute
    state=dict(split="dev",environment={"tokenizer":"a"}, index_sha256="0"*64)
    original=fingerprint(state,"candidate",True)
    assert fingerprint(dict(state,environment={"tokenizer":"b"}),"candidate",True)["comparison"]!=original["comparison"]
    monkeypatch.setattr(execute,"BUDGET",(16000,2048,512))
    assert original["comparison"]!=fingerprint(state,"candidate",True)["comparison"]
    assert len(original["production_tree"])==64
