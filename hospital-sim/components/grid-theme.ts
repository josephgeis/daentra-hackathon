import { AllCommunityModule, themeQuartz } from "ag-grid-community";
export const modules = [AllCommunityModule];
export const theme = themeQuartz.withParams({
  fontFamily: "inherit",
  fontSize: 14,
  accentColor: "#067c73",
  headerBackgroundColor: "#f6f8f8",
  headerTextColor: "#4c6362",
  borderColor: "#dce4e3",
  wrapperBorder: false,
  wrapperBorderRadius: 0,
  rowHeight: 52,
});
