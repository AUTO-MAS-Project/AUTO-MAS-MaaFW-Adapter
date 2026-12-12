import {
  DEFAULT_DROPDOWN_LIST_HEIGHT,
  DEFAULT_DROPDOWN_OVERLAY_STYLE,
  resolvePluginPopupContainer,
} from '@auto-mas/controls'

export const selectPopup = {
  getPopupContainer: resolvePluginPopupContainer,
  listHeight: DEFAULT_DROPDOWN_LIST_HEIGHT,
}

export const dropdownPopup = {
  getPopupContainer: resolvePluginPopupContainer,
  overlayStyle: DEFAULT_DROPDOWN_OVERLAY_STYLE,
}
