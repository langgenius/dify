from services.workflow.step_schema import NodeStepSchema


def test_an_agent_steps_outputs_are_compared_with_their_defaults() -> None:
    schema = NodeStepSchema()
    declared = {"name": "summary", "type": "string"}
    sent = {"type": "agent", "version": "2", "agent_declared_outputs": [declared, "x"]}

    shape = schema.current_shape(sent)

    assert shape["agent_declared_outputs"][0].items() > declared.items()
    assert shape["agent_declared_outputs"][1] == "x"
    assert schema.current_shape(shape) == shape
