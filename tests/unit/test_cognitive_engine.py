"""Unit tests for cognitive engine"""
import pytest
from blackmamba.core.engine import CognitiveEngine
from blackmamba.core.interfaces import DomainProcessor
from blackmamba.core.types import InputType
from tests.unit.test_domain_registry import MockDomainProcessor


class FailingDomainProcessor(DomainProcessor):
    """Domain processor that fails during analysis."""

    def __init__(self, name="primary"):
        self.name = name

    @property
    def domain_name(self):
        return self.name

    async def can_handle(self, input_data, context):
        return True

    async def analyze(self, input_data, context):
        raise RuntimeError("domain failed")

    async def synthesize(self, input_data, context, analysis_results):
        raise AssertionError("synthesize should not be called")


@pytest.mark.asyncio
async def test_engine_process_text(cognitive_engine, input_processor):
    """Test processing text through the engine"""
    input_data = await input_processor.process_text("Este es un texto de prueba")
    
    response = await cognitive_engine.process(input_data)
    
    assert response.input_id == input_data.id
    assert response.confidence > 0
    assert response.content is not None


@pytest.mark.asyncio
async def test_engine_process_event(cognitive_engine, input_processor):
    """Test processing events through the engine"""
    input_data = await input_processor.process_event(
        "user_action",
        {"action": "click", "target": "button"}
    )
    
    response = await cognitive_engine.process(input_data)
    
    assert response.input_id == input_data.id
    assert response.confidence > 0


@pytest.mark.asyncio
async def test_engine_with_memory(cognitive_engine, input_processor):
    """Test that engine stores in memory"""
    input_data = await input_processor.process_text("Texto para memoria")
    
    response = await cognitive_engine.process(input_data)
    
    # Check memory was used
    assert len(response.metadata.get("memory_refs", [])) > 0


@pytest.mark.asyncio
async def test_engine_domain_selection(cognitive_engine, input_processor):
    """Test that appropriate domain is selected"""
    # Text input should select text domain
    text_input = await input_processor.process_text("Texto")
    text_response = await cognitive_engine.process(text_input)
    assert text_response.metadata.get("domain") == "text_analysis"
    
    # Event input should select event domain
    event_input = await input_processor.process_event("test", {})
    event_response = await cognitive_engine.process(event_input)
    assert event_response.metadata.get("domain") == "event_processing"


@pytest.mark.asyncio
async def test_engine_invalid_input(cognitive_engine):
    """Test engine handling of invalid input"""
    from blackmamba.core.types import Input
    
    # Create invalid input
    invalid_input = Input(
        id="test",
        type=InputType.TEXT,
        content={}  # Missing required 'text' field
    )
    
    with pytest.raises(ValueError):
        await cognitive_engine.process(invalid_input)


@pytest.mark.asyncio
async def test_get_memory_context(cognitive_engine, input_processor):
    """Test retrieving memory context"""
    # Process some inputs to populate memory
    await cognitive_engine.process(
        await input_processor.process_text("Primer texto")
    )
    await cognitive_engine.process(
        await input_processor.process_text("Segundo texto")
    )
    
    # Get memory context
    context = await cognitive_engine.get_memory_context(["text"])
    
    assert len(context) > 0


@pytest.mark.asyncio
async def test_registry_engine_uses_fallback_and_records_failure(input_processor):
    """Test that execution failures trigger the configured fallback."""
    engine = CognitiveEngine(use_registry=True)
    engine.register_domain_processor(FailingDomainProcessor(), priority=10)
    engine.register_domain_processor(MockDomainProcessor("fallback"), priority=1)
    engine.router.set_fallback_chain("primary", ["fallback"])
    input_data = await input_processor.process_text("Texto")

    response = await engine.process(input_data)

    assert response.input_id == input_data.id
    assert engine.router.get_stats()["circuit_breaker_failures"]["primary"] == 1


@pytest.mark.asyncio
async def test_registry_engine_does_not_record_success_before_execution(input_processor):
    """Test that a failed execution is not reported as a routing success."""
    engine = CognitiveEngine(use_registry=True)
    engine.register_domain_processor(FailingDomainProcessor())
    engine.router.record_failure("primary")
    input_data = await input_processor.process_text("Texto")

    with pytest.raises(RuntimeError, match="domain failed"):
        await engine.process(input_data)

    assert engine.router.get_stats()["circuit_breaker_failures"]["primary"] == 2


@pytest.mark.asyncio
async def test_registry_engine_stops_cyclic_fallbacks(input_processor):
    """Test that cyclic fallback chains do not retry forever."""
    primary = FailingDomainProcessor()
    fallback = FailingDomainProcessor("fallback")
    engine = CognitiveEngine(use_registry=True)
    engine.register_domain_processor(primary, priority=10)
    engine.register_domain_processor(fallback, priority=1)
    engine.router.set_fallback_chain("primary", ["fallback"])
    engine.router.set_fallback_chain("fallback", ["primary"])
    input_data = await input_processor.process_text("Texto")

    with pytest.raises(RuntimeError, match="domain failed"):
        await engine.process(input_data)

    failures = engine.router.get_stats()["circuit_breaker_failures"]
    assert failures == {"primary": 1, "fallback": 1}
