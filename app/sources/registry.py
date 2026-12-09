from app.sources.base import BaseAdapter
from app.sources.demo import DemoAdapter
from app.sources.orsha import OrshaAdapter
from app.sources.rad import RadAirAdapter, RadIkavAdapter, RadRadiationAdapter, RadWaterAdapter

REGISTRY: dict[str, type[BaseAdapter]] = {
    RadRadiationAdapter.code: RadRadiationAdapter,
    RadAirAdapter.code: RadAirAdapter,
    RadIkavAdapter.code: RadIkavAdapter,
    RadWaterAdapter.code: RadWaterAdapter,
    OrshaAdapter.code: OrshaAdapter,
    DemoAdapter.code: DemoAdapter,
}

# Источники, которые имеет смысл собирать по расписанию/в bootstrap.
AUTO_COLLECT = [
    RadRadiationAdapter.code,
    RadAirAdapter.code,
    RadIkavAdapter.code,
    RadWaterAdapter.code,
    OrshaAdapter.code,
]
