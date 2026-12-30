"""Plate import contracts using real 3MF processing and a simulated Studio export."""

import json
import shutil
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from bambustudio_mcp.project import (
    CORE,
    HEIGHTS,
    MODEL_CONFIG,
    RANGES,
    SETTINGS,
    Project,
    children,
    metadata,
)


@pytest.fixture
def plates(project_file):
    with ZipFile(project_file) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    main = ET.fromstring(entries["3D/3dmodel.model"])
    build = children(main, "build")[0]
    build.insert(0, ET.Element(f"{{{CORE}}}item", objectid="1"))
    entries["3D/3dmodel.model"] = ET.tostring(main)
    entries[MODEL_CONFIG] = b"""<config>
      <object id="2"><part id="1" subtype="modifier_part"/></object>
      <object id="1"/>
      <plate><model_instance><metadata key="object_id" value="1"/><metadata key="instance_id" value="0"/></model_instance></plate>
      <plate><model_instance><metadata key="object_id" value="2"/><metadata key="instance_id" value="0"/></model_instance></plate>
    </config>"""
    entries[RANGES] = (
        b'<objects><object id="1"/><object id="2"><range min_z="0" max_z="1"/></object></objects>'
    )
    entries[HEIGHTS] = b"object_id=1|0;0.3\nobject_id=2|0;0.1"
    entries[SETTINGS] = json.dumps({"different_settings_to_system": ["wall_loops"], "wall_loops": "4"})
    with ZipFile(project_file, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return project_file


def test_height_ranges_use_build_order_even_when_configuration_is_reordered(plates):
    project = Project(plates)
    region = project.target("height_range", {"object_id": "2", "min_z": 0, "max_z": 1})
    assert region is project.ranges[1][0]


def test_plate_selection_preserves_only_matching_height_data(plates):
    project = Project(plates)
    project.select_plate(2, 1)
    assert project.height_lines == ["object_id=1|0;0.1"]
    assert len(project.ranges) == 1
    assert project.ranges[0].get("id") == "1"
    assert project.ranges[0][0].get("max_z") == "1"


def test_plate_copies_share_the_original_modifier(plates):
    project = Project(plates)
    project.select_plate(2, 3)
    assert [mesh["role"] for mesh in project.meshes()] == ["modifier_part"] * 3
    (plate,) = children(project.config, "plate")
    instances = [metadata(instance) for instance in children(plate, "model_instance")]
    assert [item["instance_id"] for item in instances] == ["0", "1", "2"]
    assert len({item["identify_id"] for item in instances}) == 3


def test_import_arranges_the_requested_quantity_with_designer_overrides(service, plates, monkeypatch):
    def export(executable, destination, args, **kwargs):
        assert args[:4] == ["--arrange", "1", "--orient", "0"]
        settings = json.loads(Path(args[args.index("--load-settings") + 1]).read_text())
        assert settings == {"wall_loops": "4", "layer_height": "0.2"}
        shutil.copyfile(args[-1], destination)

    monkeypatch.setattr("bambustudio_mcp.service.run_export", export)
    monkeypatch.setattr(
        service.runtime, "resolve_profile", lambda *_: {"wall_loops": "2", "layer_height": "0.2"}
    )
    opened = service.open_project(plates, process_profile="target", plate_index=2, copies=2)
    assert len(opened["project"]["meshes"]) == 2
    assert len(Project(plates).describe()["plates"]) == 2


def test_arrangement_cannot_silently_drop_copies(service, plates, monkeypatch):
    monkeypatch.setattr(
        "bambustudio_mcp.service.run_export", lambda _, dest, *a, **kw: shutil.copyfile(plates, dest)
    )
    with pytest.raises(ValueError, match="all copies"):
        service.open_project(plates, plate_index=2, copies=2)


def test_copies_require_an_explicit_plate(service, plates):
    with pytest.raises(ValueError, match="plate_index"):
        service.open_project(plates, copies=2)
