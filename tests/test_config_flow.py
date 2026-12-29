"""Tests for FritzBox VPN config flow (user, reauth, reconfigure, validation)."""

from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from custom_components.fritzbox_vpn.const import CONF_UPDATE_INTERVAL, DOMAIN
from custom_components.fritzbox_vpn.flow_forms import (
    CannotConnect,
    InvalidAuth,
    validate_host,
    validate_input,
)
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fixtures import MOCK_HOST, MOCK_PASSWORD, MOCK_USERNAME


def test_validate_host_accepts_ip_and_hostname() -> None:
    """Host validation accepts IPv4 and simple hostnames."""
    assert validate_host("192.168.178.1") == "192.168.178.1"
    assert validate_host("fritz.box") == "fritz.box"


def test_validate_host_rejects_invalid() -> None:
    """Host validation rejects empty and malformed values."""
    with pytest.raises(vol.Invalid):
        validate_host("")
    with pytest.raises(vol.Invalid):
        validate_host(".invalid")


@pytest.mark.asyncio
async def test_user_flow_create_entry(hass: HomeAssistant) -> None:
    """User flow creates config entry after successful validation."""
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(return_value={"title": f"Fritz!Box VPN ({MOCK_HOST})"}),
        ),
        patch(
            "custom_components.fritzbox_vpn.async_setup_entry",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: MOCK_HOST,
                CONF_USERNAME: MOCK_USERNAME,
                CONF_PASSWORD: MOCK_PASSWORD,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == MOCK_HOST


@pytest.mark.asyncio
async def test_user_flow_aborts_for_duplicate_host(hass: HomeAssistant) -> None:
    """Manual flow aborts when an entry for the host already exists."""
    existing = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: MOCK_HOST,
            CONF_USERNAME: MOCK_USERNAME,
            CONF_PASSWORD: MOCK_PASSWORD,
        },
    )
    existing.add_to_hass(hass)
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(return_value={"title": f"Fritz!Box VPN ({MOCK_HOST})"}),
        ),
        patch(
            "custom_components.fritzbox_vpn.async_setup_entry",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] == FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: MOCK_HOST,
                CONF_USERNAME: MOCK_USERNAME,
                CONF_PASSWORD: MOCK_PASSWORD,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.asyncio
async def test_user_flow_shows_form_when_autoconfig_host_configured(
    hass: HomeAssistant,
) -> None:
    """Autoconfig for an already-configured host shows the form, no abort."""
    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: MOCK_HOST,
            CONF_USERNAME: MOCK_USERNAME,
            CONF_PASSWORD: MOCK_PASSWORD,
        },
    )
    existing_entry.add_to_hass(hass)
    existing_config = {
        CONF_HOST: MOCK_HOST,
        CONF_USERNAME: MOCK_USERNAME,
        CONF_PASSWORD: MOCK_PASSWORD,
    }
    validate_input = AsyncMock(
        return_value={"title": f"Fritz!Box VPN ({MOCK_HOST})"}
    )
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(return_value=existing_config),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=validate_input,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"
    validate_input.assert_not_called()


@pytest.mark.asyncio
async def test_user_flow_invalid_auth(hass: HomeAssistant) -> None:
    """User flow shows invalid_auth when validation fails."""
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(side_effect=InvalidAuth),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: MOCK_HOST,
                CONF_USERNAME: MOCK_USERNAME,
                CONF_PASSWORD: "wrong",
            },
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "invalid_auth"


@pytest.mark.asyncio
async def test_user_flow_invalid_host(hass: HomeAssistant) -> None:
    """User flow shows invalid_host for malformed host."""
    with patch(
        "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
        new=AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: ".bad-host",
                CONF_USERNAME: MOCK_USERNAME,
                CONF_PASSWORD: MOCK_PASSWORD,
            },
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"][CONF_HOST] == "invalid_host"


@pytest.mark.asyncio
async def test_reauth_updates_credentials(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Reauth flow updates entry data after successful validation."""
    mock_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(return_value={"title": mock_config_entry.title}),
        ),
        patch(
            "custom_components.fritzbox_vpn.async_setup_entry",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_REAUTH,
                "entry_id": mock_config_entry.entry_id,
                "unique_id": mock_config_entry.unique_id,
            },
            data=mock_config_entry.data,
        )
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "reauth_confirm"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "new-user", CONF_PASSWORD: "new-pass"},
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert (
        hass.config_entries.async_get_entry(mock_config_entry.entry_id).data[
            CONF_USERNAME
        ]
        == "new-user"
    )


@pytest.mark.asyncio
async def test_validate_input_maps_auth_error(hass: HomeAssistant) -> None:
    """validate_input raises InvalidAuth on login failure."""
    session_mock = AsyncMock()
    session_mock.async_get_vpn_connections = AsyncMock(
        side_effect=ValueError("Login failed: Invalid SID")
    )
    session_mock.async_close = AsyncMock()

    with patch(
        "custom_components.fritzbox_vpn.flow_forms.FritzConnectionVPNSession",
        return_value=session_mock,
    ):
        with pytest.raises(InvalidAuth):
            await validate_input(
                hass,
                {
                    CONF_HOST: MOCK_HOST,
                    CONF_USERNAME: MOCK_USERNAME,
                    CONF_PASSWORD: MOCK_PASSWORD,
                },
            )


@pytest.mark.asyncio
async def test_user_autoconfig_invalid_auth(hass: HomeAssistant) -> None:
    """User flow shows form with invalid_auth when Fritz autoconfig fails."""
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(
                return_value={
                    CONF_HOST: MOCK_HOST,
                    CONF_USERNAME: MOCK_USERNAME,
                    CONF_PASSWORD: MOCK_PASSWORD,
                }
            ),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(side_effect=InvalidAuth),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "invalid_auth"


@pytest.mark.asyncio
async def test_user_autoconfig_cannot_connect(hass: HomeAssistant) -> None:
    """User flow shows form with cannot_connect when Fritz autoconfig fails."""
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(
                return_value={
                    CONF_HOST: MOCK_HOST,
                    CONF_USERNAME: MOCK_USERNAME,
                    CONF_PASSWORD: MOCK_PASSWORD,
                }
            ),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(side_effect=CannotConnect),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "cannot_connect"


@pytest.mark.asyncio
async def test_user_autoconfig_unknown_error(hass: HomeAssistant) -> None:
    """User flow shows unknown error when autoconfig raises unexpectedly."""
    with (
        patch(
            "custom_components.fritzbox_vpn.config_flow.get_existing_fritz_config",
            new=AsyncMock(
                return_value={
                    CONF_HOST: MOCK_HOST,
                    CONF_USERNAME: MOCK_USERNAME,
                    CONF_PASSWORD: MOCK_PASSWORD,
                }
            ),
        ),
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(side_effect=RuntimeError("unexpected")),
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "unknown"


@pytest.mark.asyncio
async def test_reauth_shows_error_on_validation_failure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Reauth confirm shows form again when validation fails."""
    mock_config_entry.add_to_hass(hass)

    with patch(
        "custom_components.fritzbox_vpn.flow_forms.validate_input",
        new=AsyncMock(side_effect=CannotConnect),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_REAUTH,
                "entry_id": mock_config_entry.entry_id,
                "unique_id": mock_config_entry.unique_id,
            },
            data=mock_config_entry.data,
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: MOCK_USERNAME, CONF_PASSWORD: "wrong"},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"]["base"] == "cannot_connect"


@pytest.mark.asyncio
async def test_reconfigure_updates_entry_without_creating_duplicate(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Reconfigure flow updates data/options on the existing entry only."""
    mock_config_entry.add_to_hass(hass)
    entries_before = len(hass.config_entries.async_entries(DOMAIN))

    with (
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(return_value={"title": mock_config_entry.title}),
        ),
        patch.object(
            hass.config_entries, "async_reload", new=AsyncMock()
        ) as reload_mock,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_RECONFIGURE,
                "entry_id": mock_config_entry.entry_id,
            },
        )
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "reconfigure"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.10",
                CONF_USERNAME: "new-user",
                CONF_PASSWORD: "new-pass",
                CONF_UPDATE_INTERVAL: 120,
            },
        )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert len(hass.config_entries.async_entries(DOMAIN)) == entries_before

    updated = hass.config_entries.async_get_entry(mock_config_entry.entry_id)
    assert updated is not None
    assert updated.data[CONF_HOST] == "192.168.1.10"
    assert updated.data[CONF_USERNAME] == "new-user"
    assert updated.data[CONF_PASSWORD] == "new-pass"
    assert updated.options[CONF_UPDATE_INTERVAL] == 120
    reload_mock.assert_awaited_once_with(mock_config_entry.entry_id)


@pytest.mark.asyncio
async def test_reconfigure_shows_error_on_validation_failure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Reconfigure flow shows form again when validation fails."""
    mock_config_entry.add_to_hass(hass)

    with patch(
        "custom_components.fritzbox_vpn.flow_forms.validate_input",
        new=AsyncMock(side_effect=CannotConnect),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_RECONFIGURE,
                "entry_id": mock_config_entry.entry_id,
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.10",
                CONF_USERNAME: MOCK_USERNAME,
                CONF_PASSWORD: MOCK_PASSWORD,
                CONF_UPDATE_INTERVAL: 60,
            },
        )

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"]["base"] == "cannot_connect"
    assert (
        hass.config_entries.async_get_entry(mock_config_entry.entry_id).data[CONF_HOST]
        == mock_config_entry.data[CONF_HOST]
    )


@pytest.mark.asyncio
async def test_reconfigure_reuses_stored_password_when_empty(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Reconfigure with empty password reuses the existing entry credential."""
    mock_config_entry.add_to_hass(hass)
    original_password = mock_config_entry.data[CONF_PASSWORD]

    with (
        patch(
            "custom_components.fritzbox_vpn.flow_forms.validate_input",
            new=AsyncMock(return_value={"title": mock_config_entry.title}),
        ) as validate_mock,
        patch.object(hass.config_entries, "async_reload", new=AsyncMock()),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": SOURCE_RECONFIGURE,
                "entry_id": mock_config_entry.entry_id,
            },
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.10",
                CONF_USERNAME: "new-user",
                CONF_PASSWORD: "",
                CONF_UPDATE_INTERVAL: 90,
            },
        )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    validate_mock.assert_awaited_once()
    assert validate_mock.await_args.args[1][CONF_PASSWORD] == original_password

    updated = hass.config_entries.async_get_entry(mock_config_entry.entry_id)
    assert updated is not None
    assert updated.data[CONF_PASSWORD] == original_password
    assert updated.options[CONF_UPDATE_INTERVAL] == 90


@pytest.mark.asyncio
async def test_validate_input_maps_connect_error(hass: HomeAssistant) -> None:
    """validate_input raises CannotConnect on connection errors."""
    session_mock = AsyncMock()
    session_mock.async_get_vpn_connections = AsyncMock(
        side_effect=ConnectionError("Failed to get login page")
    )
    session_mock.async_close = AsyncMock()

    with patch(
        "custom_components.fritzbox_vpn.flow_forms.FritzConnectionVPNSession",
        return_value=session_mock,
    ):
        with pytest.raises(CannotConnect):
            await validate_input(
                hass,
                {
                    CONF_HOST: MOCK_HOST,
                    CONF_USERNAME: MOCK_USERNAME,
                    CONF_PASSWORD: MOCK_PASSWORD,
                },
            )
