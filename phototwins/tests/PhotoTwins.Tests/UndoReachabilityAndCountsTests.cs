using System.Windows;
using PhotoTwins.Core.Removal;
using PhotoTwins.Tests.Support;

namespace PhotoTwins.Tests;

/// <summary>Regression checks for PhotoTwins Undo row reachability past 200 items and accurate uncertain counts.</summary>
[Collection("WPF")]
public class UndoReachabilityAndCountsTests
{
    private static UndoViewModel NewUndo(Step3Env e) => WpfHost.Run(() => new UndoViewModel(e.S, e.Vm));

    [Fact]
    public async Task Reopening_Undo_after_restoring_200_of_201_photos_keeps_the_201st_photo_reachable_and_puts_it_back()
    {
        using var e = new Step3Env("undo-201-reopen");
        for (int i = 0; i < 201; i++) e.Identical(2000 + i, $"G{i % 10}\\p{i:000}a.jpg", $"G{i % 10}\\p{i:000}b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();
        Assert.StartsWith("Removed 201 photos", e.Vm.ResultText);

        var firstOpen = NewUndo(e);
        var firstAction = Assert.Single(firstOpen.Actions);
        Assert.Equal(201, firstAction.AllRows.Count);
        await WpfHost.Run(() => firstOpen.PutBackAllAsync(firstAction.Rows.Take(200).ToList()));
        var remainingEntry = firstAction.AllRows.Single(r => r.CanPutBack).Entry;
        Assert.False(File.Exists(remainingEntry.OriginalPath));

        var reopened = NewUndo(e);
        var action = Assert.Single(reopened.Actions);
        bool rowVisible = action.Rows.Any(r => r.CanPutBack && r.ButtonVisibility == Visibility.Visible);
        bool bulkVisible = action.PutBackAllVisibility == Visibility.Visible && action.PutBackAllCommand.CanExecute(null);
        Assert.True(rowVisible || bulkVisible, "The 201st recoverable photo must remain reachable via a visible Undo control after reopening.");

        if (rowVisible)
        {
            var remainingRow = action.Rows.Single(r => r.CanPutBack);
            Assert.True(remainingRow.PutBackCommand.CanExecute(null));
            WpfHost.Run(() => remainingRow.PutBackCommand.Execute(null));
            await WpfHost.Run(() => reopened.WaitUntilIdleAsync());
        }
        else
        {
            WpfHost.Run(() => action.PutBackAllCommand.Execute(null));
            await WpfHost.Run(() => reopened.WaitUntilIdleAsync());
        }

        Assert.True(File.Exists(remainingEntry.OriginalPath));
        Assert.DoesNotContain(action.AllRows, r => r.CanPutBack);
        Assert.Equal(Visibility.Collapsed, action.PutBackAllVisibility);
        Assert.DoesNotContain("Put back all", action.MoreText);
    }

    [Fact]
    public async Task Restoring_200_of_201_photos_while_Undo_stays_open_keeps_Put_back_all_visible_for_the_201st()
    {
        using var e = new Step3Env("undo-201-open");
        for (int i = 0; i < 201; i++) e.Identical(2500 + i, $"G{i % 10}\\p{i:000}a.jpg", $"G{i % 10}\\p{i:000}b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);
        var changedProps = new List<string?>();
        action.PropertyChanged += (_, ev) => changedProps.Add(ev.PropertyName);
        var lastEntry = action.AllRows[200].Entry;
        await WpfHost.Run(() => undo.PutBackAllAsync(action.Rows));

        Assert.Equal(Visibility.Visible, action.PutBackAllVisibility);
        Assert.Contains(nameof(UndoActionVm.PutBackAllVisibility), changedProps);
        Assert.Contains(nameof(UndoActionVm.MoreText), changedProps);
        Assert.True(action.PutBackAllCommand.CanExecute(null));

        WpfHost.Run(() => action.PutBackAllCommand.Execute(null));
        await WpfHost.Run(() => undo.WaitUntilIdleAsync());

        Assert.True(File.Exists(lastEntry.OriginalPath));
        Assert.Equal(Visibility.Collapsed, action.PutBackAllVisibility);
        Assert.DoesNotContain("Put back all", action.MoreText);
    }

    [Fact]
    public void Uncertain_entries_are_excluded_from_confirmed_removed_totals_and_counted_separately()
    {
        using var e = new Step3Env("undo-unknown-mixed");
        var when = new DateTime(2026, 12, 14, 9, 0, 0);
        e.S.Journal.Append(new JournalEntry("id1", "act1", when, Path.Combine(e.Ws.Pictures, "a.jpg"), 5000, 1, "aa", "k1", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Done, Path.Combine(e.Ws.Pictures, "Duplicates to delete", "a.jpg"), null));
        e.S.Journal.Append(new JournalEntry("id2", "act1", when, Path.Combine(e.Ws.Pictures, "b.jpg"), 5000, 1, "bb", "k2", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Restored, Path.Combine(e.Ws.Pictures, "Duplicates to delete", "b.jpg"), null));
        e.S.Journal.Append(new JournalEntry("id3", "act1", when, Path.Combine(e.Ws.Pictures, "c.jpg"), 8000, 1, "cc", "k3", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted: couldn't tell where the photo is."));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);

        Assert.Contains("2 photos removed (9.8 KB)", action.Header);
        Assert.Contains("1 couldn't be checked", action.Header);
        Assert.DoesNotContain("3 photos removed", action.Header);
    }

    [Fact]
    public void Action_with_only_uncertain_entries_does_not_report_photos_removed()
    {
        using var e = new Step3Env("undo-unknown-only");
        var when = new DateTime(2026, 12, 14, 9, 5, 0);
        e.S.Journal.Append(new JournalEntry("id1", "act-unk", when, Path.Combine(e.Ws.Pictures, "c.jpg"), 8000, 1, "cc", "k3", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted: couldn't tell where the photo is."));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);

        Assert.DoesNotContain("removed", action.Header, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("1 couldn't be checked", action.Header);
    }

    [Fact]
    public void Unknown_photo_past_row_200_is_visible_on_reopen_ahead_of_restored_rows()
    {
        using var e = new Step3Env("undo-201-unknown-reopen");
        var when = new DateTime(2026, 12, 14, 9, 10, 0);
        for (int i = 0; i < 200; i++)
            e.S.Journal.Append(new JournalEntry($"r{i}", "act-unk-201", when, Path.Combine(e.Ws.Pictures, $"r{i}.jpg"), 5000, 1, "aa", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Restored, Path.Combine(e.Ws.Pictures, "Duplicates to delete", $"r{i}.jpg"), null));
        e.S.Journal.Append(new JournalEntry("u201", "act-unk-201", when, Path.Combine(e.Ws.Pictures, "missing-last.jpg"), 5000, 1, "uu", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted: couldn't tell where the photo is."));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);

        Assert.Contains(action.Rows, r => r.Entry.Id == "u201" && r.Entry.Status == EntryStatus.Unknown);
        Assert.Contains("1 couldn't be checked", action.Header);
    }

    [Fact]
    public async Task Unknown_photo_with_200_Done_photos_keeps_both_Unknown_visible_and_all_200_Done_recoverable()
    {
        using var e = new Step3Env("undo-200done-1unk");
        for (int i = 0; i < 200; i++) e.Identical(3000 + i, $"G{i % 10}\\d{i:000}a.jpg", $"G{i % 10}\\d{i:000}b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        var existing = e.S.Journal.Entries().First(x => x.Status == EntryStatus.Done);
        e.S.Journal.Append(new JournalEntry("u-extra", existing.ActionId, existing.TimeLocal, Path.Combine(e.Ws.Pictures, "uncertain-photo.jpg"), 5000, 1, "uu", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted: couldn't tell where the photo is."));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);

        Assert.Contains(action.Rows, r => r.Entry.Id == "u-extra");
        Assert.Equal(Visibility.Visible, action.PutBackAllVisibility);
        Assert.True(action.PutBackAllCommand.CanExecute(null));

        WpfHost.Run(() => action.PutBackAllCommand.Execute(null));
        await WpfHost.Run(() => undo.WaitUntilIdleAsync());

        Assert.Equal(0, action.AllRows.Count(r => r.CanPutBack));
        Assert.Equal(Visibility.Collapsed, action.PutBackAllVisibility);
        Assert.DoesNotContain("every one of them", action.MoreText);
    }

    [Theory]
    [InlineData(EntryStatus.Unknown)]
    [InlineData(EntryStatus.Gone)]
    [InlineData(EntryStatus.Restored)]
    public async Task Mixed_hidden_rows_beyond_200_never_overpromise_all_hidden_items_and_update_after_restore(string nonRecoverableStatus)
    {
        using var e = new Step3Env($"undo-mixed-202-{nonRecoverableStatus}");
        for (int i = 0; i < 201; i++) e.Identical(4000 + i, $"G{i % 10}\\m{i:000}a.jpg", $"G{i % 10}\\m{i:000}b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        var first = e.S.Journal.Entries().First(x => x.Status == EntryStatus.Done);
        var extraPath = Path.Combine(e.Ws.Pictures, $"extra-{nonRecoverableStatus}.jpg");
        e.S.Journal.Append(new JournalEntry("extra-202", first.ActionId, first.TimeLocal, extraPath, 5000, 1, "xx", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, nonRecoverableStatus, null, null));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);
        Assert.Equal(202, action.AllRows.Count);
        Assert.Equal(200, action.Rows.Count);

        // When hidden rows mix recoverable and non-recoverable entries, MoreText must never promise every hidden item comes back.
        if (nonRecoverableStatus != EntryStatus.Unknown)
        {
            Assert.DoesNotContain("every one of them", action.MoreText);
            Assert.Contains("1 can still be put back", action.MoreText);
        }

        // Simulate partial restore of visible Done rows while Undo stays open; PutBackAll remains accurate and does not overpromise.
        var toRestore = action.Rows.Where(r => r.CanPutBack).Take(199).ToList();
        await WpfHost.Run(() => undo.PutBackAllAsync(toRestore));
        Assert.Equal(Visibility.Visible, action.PutBackAllVisibility);

        // Restore remaining recoverable Done rows; final labels must drop any Put back all promise.
        WpfHost.Run(() => action.PutBackAllCommand.Execute(null));
        await WpfHost.Run(() => undo.WaitUntilIdleAsync());

        Assert.Equal(0, action.AllRows.Count(r => r.CanPutBack));
        Assert.Equal(Visibility.Collapsed, action.PutBackAllVisibility);
        Assert.DoesNotContain("Put back all", action.MoreText);
        Assert.DoesNotContain("can still be put back", action.MoreText);
    }

    [Fact]
    public async Task Over_200_Unknown_rows_stay_bounded_initially_and_all_become_reachable_via_paging_even_after_partial_restore_and_reopen()
    {
        using var e = new Step3Env("undo-over200-unknown");
        for (int i = 0; i < 2; i++) e.Identical(5000 + i, $"d{i}a.jpg", $"d{i}b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        var baseEntry = e.S.Journal.Entries().First(x => x.Status == EntryStatus.Done);
        for (int i = 0; i < 205; i++)
            e.S.Journal.Append(new JournalEntry($"unk-{i:000}", baseEntry.ActionId, baseEntry.TimeLocal, Path.Combine(e.Ws.Pictures, $"unk-{i:000}.jpg"), 5000, 1, "uu", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted: couldn't tell where the photo is."));

        var undo = NewUndo(e);
        var action = Assert.Single(undo.Actions);
        Assert.Equal(207, action.AllRows.Count);
        Assert.Equal(200, action.Rows.Count); // bounded initial list
        Assert.DoesNotContain("every one of them", action.MoreText);
        Assert.Contains("2 can still be put back", action.MoreText);

        // Partial restore of 1 of the 2 Done rows while Undo stays open.
        var oneDone = action.AllRows.First(r => r.CanPutBack);
        await WpfHost.Run(() => undo.PutBackAsync(oneDone.Entry));
        Assert.Contains("1 can still be put back", action.MoreText);
        Assert.Equal(Visibility.Visible, action.PutBackAllVisibility);

        // Paging reveals remaining Unknown rows beyond 200 without rendering unboundedly upfront.
        Assert.True(action.ShowMoreCommand.CanExecute(null));
        WpfHost.Run(() => action.ShowMoreCommand.Execute(null));
        Assert.Equal(207, action.Rows.Count);
        Assert.Contains(action.Rows, r => r.Entry.Id == "unk-204");
        Assert.Equal(Visibility.Collapsed, action.MoreVisibility);
        Assert.False(action.ShowMoreCommand.CanExecute(null));

        // Reopen after partial restore: remaining Done row and all 205 Unknown rows are still reachable.
        var reopened = NewUndo(e);
        var reopenedAction = Assert.Single(reopened.Actions);
        Assert.Equal(200, reopenedAction.Rows.Count);
        Assert.Contains("1 can still be put back", reopenedAction.MoreText);
        WpfHost.Run(() => reopenedAction.ShowMoreCommand.Execute(null));
        Assert.Equal(207, reopenedAction.Rows.Count);
        Assert.Contains(reopenedAction.Rows, r => r.Entry.Id == "unk-204");
        Assert.Contains(reopenedAction.Rows, r => r.CanPutBack);
    }

    [Fact]
    public void Exact_202_row_case_201_Done_plus_1_Unknown_keeps_hidden_list_honest_even_if_Unknown_is_past_200()
    {
        using var e = new Step3Env("undo-202-direct");
        var when = new DateTime(2026, 12, 14, 9, 15, 0);
        var rows = new List<UndoRowVm>();
        var undo = NewUndo(e);
        for (int i = 0; i < 201; i++)
            rows.Add(new UndoRowVm(new JournalEntry($"d{i}", "a1", when, Path.Combine(e.Ws.Pictures, $"d{i}.jpg"), 5000, 1, "aa", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Done, Path.Combine(e.Ws.Pictures, "Duplicates to delete", $"d{i}.jpg"), null), undo));
        rows.Add(new UndoRowVm(new JournalEntry("u1", "a1", when, Path.Combine(e.Ws.Pictures, "u1.jpg"), 5000, 1, "uu", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted"), undo));

        var action = new UndoActionVm("header", rows, new RelayCommand(() => { }, () => true));

        Assert.Equal(200, action.Rows.Count);
        Assert.DoesNotContain("every one of them", action.MoreText);
        Assert.Contains("1 can still be put back", action.MoreText);
        Assert.Equal(Visibility.Visible, action.PutBackAllVisibility);
    }

    [Fact]
    public void UndoView_with_More_and_Show_more_button_has_no_clipped_or_low_contrast_text()
    {
        using var e = new Step3Env("undo-view-layout");
        var when = new DateTime(2026, 12, 14, 9, 20, 0);
        for (int i = 0; i < 201; i++)
            e.S.Journal.Append(new JournalEntry($"d{i}", "a1", when, Path.Combine(e.Ws.Pictures, $"d{i}.jpg"), 5000, 1, "aa", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Done, Path.Combine(e.Ws.Pictures, "Duplicates to delete", $"d{i}.jpg"), null));
        e.S.Journal.Append(new JournalEntry("u1", "a1", when, Path.Combine(e.Ws.Pictures, "u1.jpg"), 5000, 1, "uu", "k", Path.Combine(e.Ws.Pictures, "k.jpg"), RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted"));

        var undo = NewUndo(e);
        foreach (var dark in new[] { false, true })
        {
            WpfHost.SetTheme(dark);
            var problems = WpfHost.Run(() =>
            {
                var view = new UndoView { DataContext = undo };
                SelfCheck.Host(view, 940, 640, 1.5);
                var p = SelfCheck.FindCutOffText(view);
                p.AddRange(SelfCheck.FindLowContrastText(view, SelfCheck.PageBackground()));
                p.AddRange(GlassChecks.WorstCase(view));
                return p;
            });
            Assert.Empty(problems);
        }
        WpfHost.SetTheme(false);
    }

    [Fact]
    public async Task Unknown_Gone_And_Restored_Rows_Suppress_WhereText_Location_While_Done_Keeps_It_And_PutBack_Updates_Live()
    {
        using var e = new Step3Env("undo-where-accuracy");
        var when = new DateTime(2026, 12, 14, 10, 0, 0);
        // Seed Done, Unknown, Gone, Restored entries for both Recycle Bin and Duplicates-to-delete methods.
        var doneBinPath = Path.Combine(e.Ws.Pictures, "done_bin.jpg");
        var binDir = Path.Combine(e.Ws.Root, "fake-bin");
        Directory.CreateDirectory(binDir);
        var binCopy = Path.Combine(binDir, "done_bin.jpg");
        var bytes = TestPhotoFactory.StandIn(150, 4096);
        File.WriteAllBytes(binCopy, bytes);
        string sha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
        string keeper = Path.Combine(e.Ws.Pictures, "keeper.jpg");

        e.S.Journal.Append(new JournalEntry("done-bin", "a-bin", when, doneBinPath, bytes.Length, 1, sha, "k", keeper, RemoveMethod.Recycle, EntryStatus.Done, binCopy, null));
        e.S.Journal.Append(new JournalEntry("unk-bin", "a-bin", when, Path.Combine(e.Ws.Pictures, "unk_bin.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Recycle, EntryStatus.Unknown, null, "Interrupted"));
        e.S.Journal.Append(new JournalEntry("gone-bin", "a-bin", when, Path.Combine(e.Ws.Pictures, "gone_bin.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Recycle, EntryStatus.Gone, null, null));
        e.S.Journal.Append(new JournalEntry("rest-bin", "a-bin", when, Path.Combine(e.Ws.Pictures, "rest_bin.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Recycle, EntryStatus.Restored, null, null));

        e.S.Journal.Append(new JournalEntry("done-fld", "a-fld", when.AddMinutes(-1), Path.Combine(e.Ws.Pictures, "done_fld.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Done, Path.Combine(e.Ws.Pictures, "Duplicates to delete", "done_fld.jpg"), null));
        e.S.Journal.Append(new JournalEntry("unk-fld", "a-fld", when.AddMinutes(-1), Path.Combine(e.Ws.Pictures, "unk_fld.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted"));
        e.S.Journal.Append(new JournalEntry("gone-fld", "a-fld", when.AddMinutes(-1), Path.Combine(e.Ws.Pictures, "gone_fld.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Gone, null, null));
        e.S.Journal.Append(new JournalEntry("rest-fld", "a-fld", when.AddMinutes(-1), Path.Combine(e.Ws.Pictures, "rest_fld.jpg"), 4096, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Restored, null, null));

        // Put back live on 207-row batch via holding folder (Folder method) too.
        var holding = Path.Combine(e.Ws.Pictures, "Duplicates to delete");
        Directory.CreateDirectory(holding);
        for (int i = 0; i < 205; i++)
        {
            var dest = Path.Combine(holding, $"b{i:000}.jpg");
            File.WriteAllBytes(dest, bytes);
            e.S.Journal.Append(new JournalEntry($"b{i:000}", "batch-207", when.AddMinutes(1), Path.Combine(e.Ws.Pictures, $"b{i:000}.jpg"), bytes.Length, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Done, dest, null));
        }
        e.S.Journal.Append(new JournalEntry("b-unk-1", "batch-207", when.AddMinutes(1), Path.Combine(e.Ws.Pictures, "b_unk_1.jpg"), bytes.Length, 1, sha, "k", keeper, RemoveMethod.Recycle, EntryStatus.Unknown, null, "Interrupted"));
        e.S.Journal.Append(new JournalEntry("b-unk-2", "batch-207", when.AddMinutes(1), Path.Combine(e.Ws.Pictures, "b_unk_2.jpg"), bytes.Length, 1, sha, "k", keeper, RemoveMethod.Folder, EntryStatus.Unknown, null, "Interrupted"));

        var undo = NewUndo(e);
        var byId = undo.Actions.SelectMany(a => a.AllRows).ToDictionary(r => r.Entry.Id);

        Assert.Equal("In the Recycle Bin", byId["done-bin"].WhereText);
        Assert.Equal(Visibility.Visible, byId["done-bin"].WhereVisibility);
        Assert.Equal("In the \"Duplicates to delete\" folder", byId["done-fld"].WhereText);
        Assert.Equal(Visibility.Visible, byId["done-fld"].WhereVisibility);

        foreach (var id in new[] { "unk-bin", "gone-bin", "rest-bin", "unk-fld", "gone-fld", "rest-fld", "b-unk-1", "b-unk-2" })
        {
            Assert.Equal("", byId[id].WhereText);
            Assert.Equal(Visibility.Collapsed, byId[id].WhereVisibility);
        }

        // Live transition when Put back succeeds on Done row: location suppresses without new claims.
        var targetRow = byId["b000"];
        Assert.Equal("In the \"Duplicates to delete\" folder", targetRow.WhereText);
        await WpfHost.Run(() => undo.PutBackAsync(targetRow.Entry));
        Assert.Equal(EntryStatus.Restored, targetRow.Entry.Status);
        Assert.Equal("", targetRow.WhereText);
        Assert.Equal(Visibility.Collapsed, targetRow.WhereVisibility);
    }

    [Fact]
    public async Task Long_201_Conflict_Error_List_And_Mixed_Batch_Keep_Undo_Actions_ShowMore_And_Close_Reachable()
    {
        using var e = new Step3Env("undo-201-errors-mixed");
        for (int i = 0; i < 205; i++)
            e.Identical(4000 + i, $"G{i % 10}\\conflict_sample_photo_{i:000}_a.jpg", $"G{i % 10}\\conflict_sample_photo_{i:000}_b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        var undoCheck = NewUndo(e);
        var entries = Assert.Single(undoCheck.Actions).AllRows.Select(r => r.Entry).ToList();
        Assert.Equal(205, entries.Count);

        // Place new conflicting files at the first 105 original paths (leaving 100 clear for mixed success/failure).
        for (int i = 0; i < 105; i++)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(entries[i].OriginalPath)!);
            File.WriteAllText(entries[i].OriginalPath, $"occupant-{i}");
        }

        await WpfHost.Run(async () =>
        {
            var win = new UndoWindow(e.S, e.Vm);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 700));
            var view = win.View;
            var scroller = win.ViewportScrollerControl;
            win.Content = null;
            var host = SelfCheck.Host(scroller, 652, 700, 1);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 700), 652, 700);
            WpfHost.DoEvents();
            host.UpdateLayout();

            await win.Model.PutBackAllAsync(win.Model.Actions[0].AllRows);
            WpfHost.DoEvents();
            host.UpdateLayout();

            // Mixed outcomes: 100 restored, 105 left untouched with occupant files intact.
            for (int i = 0; i < 105; i++)
                Assert.Equal($"occupant-{i}", File.ReadAllText(entries[i].OriginalPath));

            Assert.Equal(Visibility.Visible, win.Model.MessageVisibility);
            Assert.True(view.MessageCard.ActualHeight <= 145, $"Message card exceeded bounded height ({view.MessageCard.ActualHeight:0.0}).");
            Assert.True(view.MessageScroller.ScrollableHeight > 0, "Long error list must scroll inside MessageScroller.");
            Assert.True(view.ActionsScroller.ActualHeight >= 350, $"Actions list viewport lost too much height ({view.ActionsScroller.ActualHeight:0.0}).");

            var putBack = FindExactButton(view, "Put back");
            var putBackAll = FindExactButton(view, "Put back all");
            var showMore = FindExactButton(view, "Show more");
            var close = FindExactButton(view, "Close");
            Assert.NotNull(putBack);
            Assert.NotNull(putBackAll);
            Assert.NotNull(showMore);
            Assert.NotNull(close);

            // Shrink to minimum 620x400 height and verify conflicts with 201+ total errors still leave list, Show more, Put back, and Close reachable.
            host.Width = 620;
            host.Height = 400;
            host.Measure(new Size(620, 400));
            host.Arrange(new Rect(0, 0, 620, 400));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 620, 400), 620, 400);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.True(view.ActionsScroller.ActualHeight >= 100, $"Actions list viewport collapsed at 620x400 ({view.ActionsScroller.ActualHeight:0.0}).");
            foreach (var btn in new[] { putBack!, putBackAll!, showMore!, close! })
            {
                btn.BringIntoView();
                WpfHost.DoEvents();
                host.UpdateLayout();
                var pt = btn.TranslatePoint(new Point(0, 0), host);
                Assert.True(pt.X >= -0.5 && pt.X + btn.ActualWidth <= 620.5, $"Button '{btn.Content}' overflowed width.");
                Assert.True(pt.Y >= -0.5 && pt.Y + btn.ActualHeight <= 400.5, $"Button '{btn.Content}' overflowed height.");
            }
            Assert.Empty(SelfCheck.FindCutOffText(view));
            win.Close();
        });
    }

    private static System.Windows.Controls.Button? FindExactButton(DependencyObject root, string text)
    {
        if (root is System.Windows.Controls.Button b && b.Content is string s && string.Equals(s, text, StringComparison.Ordinal) && b.Visibility == Visibility.Visible)
            return b;
        int n = System.Windows.Media.VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindExactButton(System.Windows.Media.VisualTreeHelper.GetChild(root, i), text) is { } found) return found;
        return null;
    }
}
